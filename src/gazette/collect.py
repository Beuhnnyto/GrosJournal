"""Un passage de collecte pour une source, et ce qu'il change à l'état de la source.

Rien ici ne touche à la base : `flows.py` lit l'état dans la table `sources`, appelle
`collecter`, calcule le nouvel état avec `apres_passage` et l'enregistre. On peut donc tout
tester avec un simple serveur HTTP local.
"""

import time
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Literal, get_args

from gazette.fetch import ErreurPermanente, ErreurTransitoire, telecharger
from gazette.parse import parse_feed
from gazette.sources import Source
from gazette.storage import ecrire_article

SEUIL_SOMMEIL = 3  # échecs consécutifs avant de mettre la source en sommeil

Statut = Literal["ok", "inchange", "echec", "sommeil"]


@dataclass(frozen=True)
class EtatSource:
    """Une ligne de la table `sources`, plus la Source lue dans sources.csv."""

    source: Source
    derniere_reussite: datetime | None = None
    echecs_consecutifs: int = 0
    etag: str | None = None
    last_modified: str | None = None
    derniere_erreur: str | None = None

    @property
    def en_sommeil(self) -> bool:
        return self.echecs_consecutifs >= SEUIL_SOMMEIL


@dataclass(frozen=True)
class Bilan:
    """Ce qui s'est passé pendant un passage, pour une source."""

    statut: Statut
    recus: int = 0  # items présents dans le flux
    ecrits: int = 0  # nouveaux fichiers écrits
    ignores: int = 0  # déjà collectés, ou sans titre / sans lien
    duree: float = 0.0  # secondes
    etag: str | None = None
    last_modified: str | None = None
    erreur: str | None = None


def collecter(
    etat: EtatSource,
    *,
    data_dir: Path,
    user_agent: str,
    timeout: float,
    maintenant: datetime,
    attentes: tuple[float, ...] = (2.0, 4.0),
) -> Bilan:
    """Télécharge, lit et écrit les articles d'une source. Ne lève jamais d'exception."""
    if etat.en_sommeil:
        return Bilan("sommeil")

    debut = time.perf_counter()
    try:
        reponse = telecharger(
            etat.source.url,
            user_agent=user_agent,
            timeout=timeout,
            etag=etat.etag,
            last_modified=etat.last_modified,
            attentes=attentes,
        )
        if reponse.statut == 304:
            return Bilan(
                "inchange",
                duree=time.perf_counter() - debut,
                etag=reponse.etag,
                last_modified=reponse.last_modified,
            )
        lecture = parse_feed(reponse.contenu, etat.source, maintenant)
        ecrits = sum(ecrire_article(data_dir, etat.source, a) for a in lecture.articles)
    except (ErreurTransitoire, ErreurPermanente, ValueError) as exc:
        # ValueError = flux illisible (page HTML anti-bot, XML cassé) : une erreur permanente
        return Bilan("echec", duree=time.perf_counter() - debut, erreur=str(exc))
    except OSError as exc:  # disque plein, droits… : on le signale sans casser les autres
        return Bilan("echec", duree=time.perf_counter() - debut, erreur=f"écriture : {exc}")
    except Exception as exc:  # un bug imprévu sur ce flux ne doit pas arrêter les autres sources
        return Bilan("echec", duree=time.perf_counter() - debut, erreur=f"inattendue : {exc!r}")

    return Bilan(
        "ok",
        recus=lecture.recus,
        ecrits=ecrits,
        ignores=lecture.recus - ecrits,
        duree=time.perf_counter() - debut,
        etag=reponse.etag,
        last_modified=reponse.last_modified,
    )


def apres_passage(etat: EtatSource, bilan: Bilan, maintenant: datetime) -> EtatSource:
    """Le nouvel état de la source après ce passage (fonction pure)."""
    if bilan.statut == "sommeil":
        return etat
    if bilan.statut == "echec":
        return replace(
            etat, echecs_consecutifs=etat.echecs_consecutifs + 1, derniere_erreur=bilan.erreur
        )
    # "ok" ou "inchange" (304) : la source répond, on remet le compteur à zéro
    return replace(
        etat,
        derniere_reussite=maintenant,
        echecs_consecutifs=0,
        etag=bilan.etag,
        last_modified=bilan.last_modified,
        derniere_erreur=None,
    )


def ligne_journal(etat: EtatSource, bilan: Bilan) -> str:
    """La ligne de journal d'une source. `etat` est l'état *après* le passage."""
    nom = etat.source.name
    if bilan.statut == "sommeil":
        return (
            f"{nom} | EN SOMMEIL ({etat.echecs_consecutifs} échecs) : {etat.derniere_erreur} "
            f'| réveiller : gazette reveiller "{nom}"'
        )
    if bilan.statut == "echec":
        return (
            f"{nom} | ÉCHEC {etat.echecs_consecutifs}/{SEUIL_SOMMEIL} : {bilan.erreur} "
            f"| {bilan.duree:.2f} s"
        )
    libelle = "ok" if bilan.statut == "ok" else "inchangé (304)"
    return (
        f"{nom} | {libelle} | reçus={bilan.recus} écrits={bilan.ecrits} "
        f"ignorés={bilan.ignores} | {bilan.duree:.2f} s"
    )


def ligne_totaux(bilans: list[Bilan]) -> str:
    """Les compteurs du passage, toutes sources confondues."""
    compte = {statut: sum(b.statut == statut for b in bilans) for statut in get_args(Statut)}
    return (
        f"Total : {len(bilans)} sources, {compte['ok'] + compte['inchange']} ok, "
        f"{compte['echec']} échec, {compte['sommeil']} en sommeil "
        f"| reçus={sum(b.recus for b in bilans)} écrits={sum(b.ecrits for b in bilans)} "
        f"ignorés={sum(b.ignores for b in bilans)}"
    )
