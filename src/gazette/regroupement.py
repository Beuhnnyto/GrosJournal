"""Un run de regroupement, assemblé : vecteurs → BERTopic → métriques → MLflow (TD 5).

Le modèle BERTopic de chaque run devient une version de `gazette-themes-bertopic` au registre
MLflow (modele_themes.py) ; l'alias `en-base` suit la version dont les thèmes sont en base.

`executer_run` n'a ni Prefect ni base : les tests lui donnent un cache en mémoire et un faux
encodeur. `regrouper_depuis_base` est la colle commune au flow (flows.py) et à la commande
`gazette regrouper` : vrais articles, vrai cache (db.CacheBase), vrai modèle.
"""

import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import mlflow
import psycopg

from gazette.clustering import ConfigRegroupement
from gazette.config import Settings
from gazette.db import (
    CacheBase,
    articles_fenetre,
    enregistrer_regroupement,
    faits_divers_recents,
    prendre_verrou_regroupement,
)
from gazette.faits_divers import arbre_faits_divers, noms_departements
from gazette.modele_themes import enregistrer_modele, marquer_en_base
from gazette.rapport import jour_paris
from gazette.suivi import EXPERIENCE, journaliser, journaliser_faits_divers
from gazette.themes import ArticleFenetre, RunTermine, hash_entree, metriques, regrouper
from gazette.vecteurs import CacheVecteurs, Encodeur, encodeur_st, vectoriser

LIEN_INTERNE = "http://mlflow:5000"
# 127.0.0.1 et non localhost : sur macOS, localhost:5000 tombe sur le récepteur AirPlay (403)
LIEN_PC = "http://127.0.0.1:5000"


class RegroupementEnCours(RuntimeError):
    """Un autre regroupement tourne déjà : on ne lance pas le second."""


@dataclass(frozen=True)
class ExclusDuRun:
    """Les faits divers de la fenêtre, écartés du regroupement (tracés dans le run)."""

    faits_divers: list[dict[str, Any]]
    regles_path: Path
    departements: dict[str, str]  # code → nom, pour nommer les nœuds de l'arbre


def executer_run(
    articles: list[ArticleFenetre],
    cache: CacheVecteurs,
    encodeur: Encodeur,
    config: ConfigRegroupement,
    *,
    maintenant: datetime,
    declencheur: str,
    config_path: Path,
    git_commit: str,
    exclus: ExclusDuRun | None = None,
) -> RunTermine | None:
    """Regroupe `articles` et trace le run. None s'il y a trop peu d'articles (aucun run).

    L'appelant a déjà choisi le serveur (mlflow.set_tracking_uri). Le run est ouvert AVANT tout
    calcul : si MLflow est injoignable, on le sait tout de suite et rien n'est calculé. Une
    erreur pendant le run le marque FAILED dans MLflow, puis remonte à l'appelant.
    """
    if len(articles) < config.min_articles:
        return None
    debut_chrono = time.perf_counter()
    jour = jour_paris(maintenant)
    debut = maintenant - timedelta(hours=config.fenetre_heures)
    hash_ = hash_entree(articles)

    mlflow.set_experiment(EXPERIENCE)
    with mlflow.start_run(
        run_name=f"themes-{jour.isoformat()}",
        tags={"declencheur": declencheur, "git_commit": git_commit},
    ) as run:
        # une durée par étape : c'est là qu'on cherche quand un run est lent
        chrono = Chrono()
        textes = {a.id: a.texte for a in articles}
        vecteurs, calcules = vectoriser(textes, cache, encodeur, config.modele)
        chrono.etape("vecteurs")
        regroupement = regrouper(articles, vecteurs, config)
        chrono.etape("regroupement")
        mesures = metriques(regroupement.affectations, vecteurs)
        mesures["vecteurs_calcules"] = calcules
        themes_fd, affectations_fd = [], []
        if exclus is not None:
            # le cluster à part : Faits divers > département > commune
            themes_fd, affectations_fd = arbre_faits_divers(
                exclus.faits_divers, exclus.departements
            )
            mesures["faits_divers_exclus"] = len(exclus.faits_divers)
            mesures["faits_divers_communes"] = sum(t.type == "commune" for t in themes_fd)
            mesures["faits_divers_departements"] = sum(t.type == "departement" for t in themes_fd)
        with tempfile.TemporaryDirectory() as dossier:
            # sans les poids du modèle de vecteurs : seulement son nom (révision dans le run)
            regroupement.modele.save(
                dossier,
                serialization="safetensors",
                save_ctfidf=True,
                # False : sinon BERTopic.load (rechargement depuis le registre) téléchargerait le
                # modèle de vecteurs sans sa révision figée. ModeleThemes le charge lui-même,
                # avec nom ET révision (model_config).
                save_embedding_model=False,
            )
            version_modele = enregistrer_modele(
                Path(dossier), config.modele_nom, config.modele_revision
            )
        chrono.etape("registre")
        journaliser(regroupement, articles, config, config_path, mesures, debut, maintenant, hash_)
        if exclus is not None:
            journaliser_faits_divers(
                exclus.faits_divers, exclus.regles_path, themes_fd, affectations_fd
            )
        chrono.etape("suivi")
        mlflow.log_metrics(chrono.durees(debut_chrono))
        mlflow.set_tag("version_modele", version_modele)
    return RunTermine(
        run_id=run.info.run_id,
        jour=jour,
        fenetre_debut=debut,
        fenetre_fin=maintenant,
        hash_entree=hash_,
        regroupement=regroupement,
        metriques={**mesures, **chrono.durees(debut_chrono)},
        version_modele=version_modele,
        themes_faits_divers=themes_fd,
        affectations_faits_divers=affectations_fd,
    )


class Chrono:
    """Durée de chaque étape d'un run, en secondes (métriques duree_<etape>_s et duree_s)."""

    def __init__(self) -> None:
        self._dernier = time.perf_counter()
        self._durees: dict[str, float] = {}

    def etape(self, nom: str) -> None:
        maintenant = time.perf_counter()
        self._durees[f"duree_{nom}_s"] = round(maintenant - self._dernier, 2)
        self._dernier = maintenant

    def durees(self, debut: float) -> dict[str, float]:
        return {**self._durees, "duree_s": round(time.perf_counter() - debut, 1)}


def regrouper_depuis_base(
    settings: Settings,
    config: ConfigRegroupement,
    maintenant: datetime,
    declencheur: str,
) -> tuple[RunTermine | None, int]:
    """Lit la fenêtre en base, lance le run, enregistre les thèmes. Renvoie (run, nb d'articles).

    Lève RuntimeError si MLFLOW_TRACKING_URI manque : pas de thèmes non tracés ; et
    RegroupementEnCours si un autre regroupement tourne déjà.
    """
    if not settings.mlflow_tracking_uri:
        raise RuntimeError("MLFLOW_TRACKING_URI absent : thèmes non calculés (non tracés)")
    mlflow.set_tracking_uri(settings.mlflow_tracking_uri)
    debut = maintenant - timedelta(hours=config.fenetre_heures)
    with psycopg.connect(settings.database_url) as conn:
        if not prendre_verrou_regroupement(conn):
            raise RegroupementEnCours("un regroupement est déjà en cours : rien de lancé")
        conn.commit()  # le verrou tient jusqu'à la fermeture, transaction ou pas
        articles = articles_fenetre(conn, debut, maintenant)  # sans les faits divers
        if len(articles) < config.min_articles:
            return None, len(articles)
        exclus = ExclusDuRun(
            faits_divers_recents(conn, debut, maintenant),
            settings.faits_divers_path,
            noms_departements(settings.faits_divers_path.parent),
        )
        run = executer_run(
            articles,
            CacheBase(conn),
            encodeur_st(config.modele_nom, config.modele_revision),
            config,
            maintenant=maintenant,
            declencheur=declencheur,
            config_path=settings.clustering_path,
            git_commit=settings.git_commit,
            exclus=exclus,
        )
        # écrit APRÈS la fin du run MLflow : pas de thèmes en base sans run tracé
        enregistrer_regroupement(conn, run)
    marquer_en_base(run.version_modele)
    return run, len(articles)


def lien_run(tracking_uri: str, run_id: str) -> str:
    """L'adresse du run dans l'interface MLflow, ouvrable depuis ce PC."""
    experience = mlflow.get_run(run_id).info.experiment_id
    base = tracking_uri.rstrip("/").replace(LIEN_INTERNE, LIEN_PC)
    return f"{base}/#/experiments/{experience}/runs/{run_id}"
