"""Le registre des versions du regroupement (TD 6) : laquelle est en service, et comment on en
change (promotion, retour arrière). Le SQL est dans db.py ; ici, les règles.

Une version = un clustering.yaml (paramètres + modèle de vecteurs), reconnue par son empreinte.
- `proposer` : une empreinte jamais vue est enregistrée puis promue d'office (le merge sur main a
  été évalué par la CI) ; une empreinte déjà connue ne change rien, même retirée : un retour
  arrière tient au redémarrage suivant.
- `promouvoir` / `retour_arriere` : un seul statut `production` à la fois, chaque changement daté
  avec son auteur et sa raison (table historique_versions).
- La table fait foi ; `copier_dans_mlflow` pose l'alias `production` dans le registre MLflow pour
  que l'interface MLflow montre la même chose.
"""

import re
from dataclasses import dataclass

import httpx
import psycopg
from mlflow import MlflowClient

from gazette.clustering import config_depuis_octets
from gazette.db import (
    VersionModele,
    changer_statut,
    dernier_run_accepte,
    inserer_version,
    version_par_empreinte,
    version_par_numero,
    version_production,
    versions_promues,
)
from gazette.modele_themes import NOM_MODELE

ALIAS_PRODUCTION = "production"
CHEMIN_CONFIG = "config/clustering.yaml"
SOURCE = re.compile(r"github:([\w.-]+)/([\w.-]+)@([\w./-]+)")


class RegistreErreur(RuntimeError):
    """Un changement de version impossible, ou une config distante illisible : rien n'a changé."""


def version_en_service(conn: psycopg.Connection) -> VersionModele:
    version = version_production(conn)
    if version is None:
        raise RegistreErreur("aucune version en service : le registre est vide")
    return version


def proposer(
    conn: psycopg.Connection,
    yaml: bytes,
    origine: str,
    commit: str | None,
    auteur: str | None,
    par_qui: str,
) -> VersionModele | None:
    """Enregistre et promeut ce clustering.yaml si son empreinte est nouvelle ; sinon None.

    Lève ValueError (message de clustering.py) si le fichier est invalide : rien n'est écrit.
    """
    config = config_depuis_octets(yaml)
    if version_par_empreinte(conn, config.empreinte) is not None:
        return None
    with conn.transaction():
        numero = inserer_version(
            conn, config.empreinte, config.brut, yaml.decode("utf-8"), origine, commit, auteur
        )
        changer_statut(conn, numero, "candidat", "enregistree", par_qui, f"vue : {origine}")
        return _mettre_en_service(conn, numero, "promue", par_qui, f"nouvelle version ({origine})")


def promouvoir(
    conn: psycopg.Connection, version: int, par_qui: str, raison: str | None
) -> VersionModele:
    """Met une version connue en service (l'ancienne est retirée)."""
    if version_par_numero(conn, version) is None:
        raise RegistreErreur(f"version {version} inconnue (voir `gazette versions`)")
    with conn.transaction():
        return _mettre_en_service(conn, version, "promue", par_qui, raison)


def retour_arriere(conn: psycopg.Connection, par_qui: str, raison: str | None) -> VersionModele:
    """Remet en service la version qui l'était avant la version actuelle."""
    actuelle = version_en_service(conn)
    precedentes = [v for v in versions_promues(conn) if v != actuelle.version]
    if not precedentes:
        raise RegistreErreur("pas de version précédente : rien n'a changé")
    with conn.transaction():
        return _mettre_en_service(conn, precedentes[0], "retour_arriere", par_qui, raison)


def _mettre_en_service(
    conn: psycopg.Connection, version: int, action: str, par_qui: str, raison: str | None
) -> VersionModele:
    actuelle = version_production(conn)
    if actuelle is not None and actuelle.version == version:
        return actuelle
    if actuelle is not None:
        changer_statut(conn, actuelle.version, "retiree", "retiree", par_qui, raison)
    changer_statut(conn, version, "production", action, par_qui, raison)
    return version_par_numero(conn, version)


@dataclass(frozen=True)
class ConfigDistante:
    yaml: bytes
    commit: str
    auteur: str


def lire_main(
    source: str,
    client: httpx.Client,
    api: str = "https://api.github.com",
    brut: str = "https://raw.githubusercontent.com",
) -> ConfigDistante:
    """Le clustering.yaml de la branche, et le dernier commit qui l'a modifié (dépôt public).

    `source` = « github:proprio/depot@branche » (CONFIG_DEPUIS). Toute erreur → RegistreErreur.
    """
    trouve = SOURCE.fullmatch(source)
    if trouve is None:
        raise RegistreErreur(f"CONFIG_DEPUIS mal écrit : {source!r} (github:proprio/depot@branche)")
    proprio, depot, branche = trouve.groups()
    try:
        reponse = client.get(
            f"{api}/repos/{proprio}/{depot}/commits",
            params={"path": CHEMIN_CONFIG, "sha": branche, "per_page": 1},
            timeout=10,
        )
        reponse.raise_for_status()
        commits = reponse.json()
        if not commits:
            raise RegistreErreur(f"aucun commit ne touche {CHEMIN_CONFIG} sur {branche}")
        sha = commits[0]["sha"]
        auteur = (commits[0].get("author") or {}).get("login") or commits[0]["commit"]["author"][
            "name"
        ]
        fichier = client.get(f"{brut}/{proprio}/{depot}/{sha}/{CHEMIN_CONFIG}", timeout=10)
        fichier.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise RegistreErreur(f"GitHub a répondu {exc.response.status_code}") from exc
    except httpx.HTTPError as exc:
        raise RegistreErreur(f"GitHub injoignable ({type(exc).__name__})") from exc
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise RegistreErreur(f"réponse illisible de GitHub ({exc})") from exc
    return ConfigDistante(yaml=fichier.content, commit=sha, auteur=auteur)


def copier_dans_mlflow(conn: psycopg.Connection, client: MlflowClient) -> str | None:
    """Pose l'alias `production` sur le modèle entraîné du dernier run accepté de la version en
    service. Renvoie le n° de version MLflow, None s'il n'y a rien à copier. Les erreurs MLflow
    remontent : l'appelant en fait un avertissement (la table fait foi)."""
    version = version_production(conn)
    if version is None:
        return None
    run_id = dernier_run_accepte(conn, version.version)
    if run_id is None:
        return None
    modeles = [
        m for m in client.search_model_versions(f"run_id='{run_id}'") if m.name == NOM_MODELE
    ]
    if not modeles:
        return None
    numero = modeles[0].version
    client.set_registered_model_alias(NOM_MODELE, ALIAS_PRODUCTION, numero)
    client.set_model_version_tag(NOM_MODELE, numero, "version_config", str(version.version))
    return str(numero)
