"""Flow Prefect : un passage de collecte sur toutes les sources actives."""

import time
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

import psycopg
from prefect import flow, get_run_logger, task

from gazette.collect import Bilan, EtatSource, apres_passage, collecter, ligne_journal, ligne_totaux
from gazette.config import Settings
from gazette.db import enregistrer_etat, lire_etats, synchroniser_sources
from gazette.journal import ecrire_evenement, evenement_passage, evenement_source
from gazette.sources import load_sources


# Pas de `retries` Prefect : la reprise est faite dans fetch.telecharger, qui sait distinguer
# une panne passagère (503 : on réessaie) d'une panne définitive (404 : on n'insiste pas).
@task(name="collecter-source", task_run_name="collecter-{etat.source.slug}")
def collecter_source(etat: EtatSource, settings: Settings, maintenant: datetime) -> Bilan:
    return collecter(
        etat,
        data_dir=settings.data_dir,
        user_agent=settings.user_agent,
        timeout=settings.http_timeout,
        maintenant=maintenant,
    )


@flow(name="ingest-feeds")
def ingest_feeds(sources_path: str | None = None) -> dict[str, dict]:
    """Collecte chaque source active ; met à jour la table `sources`.

    Une source en échec n'empêche pas les autres d'être collectées. Le run finit en échec
    (rouge dans Prefect) si au moins une source a échoué pendant ce passage.
    """
    logger = get_run_logger()
    settings = Settings.from_env()
    toutes = load_sources(Path(sources_path) if sources_path else settings.sources_path, False)
    maintenant = datetime.now(UTC)
    debut = time.perf_counter()

    with psycopg.connect(settings.database_url) as conn:
        synchroniser_sources(conn, toutes)
        etats = lire_etats(conn, [s for s in toutes if s.actif])

        # une tâche par source : chaque source est un éditeur différent, donc une seule
        # requête à la fois par éditeur (pas de « parallélisme sauvage »)
        futures = {
            etat.source.name: collecter_source.submit(etat, settings, maintenant)
            for etat in etats
            if not etat.en_sommeil
        }

        bilans: dict[str, Bilan] = {}
        for etat in etats:
            if etat.en_sommeil:
                bilan, nouvel_etat = Bilan("sommeil"), etat
                # à chaque passage, pour que quelqu'un le voie
                logger.error(ligne_journal(etat, bilan))
            else:
                bilan = futures[etat.source.name].result()
                nouvel_etat = apres_passage(etat, bilan, maintenant)
                enregistrer_etat(conn, nouvel_etat)
                log = logger.error if bilan.statut == "echec" else logger.info
                log(ligne_journal(nouvel_etat, bilan))
            # la même information, en JSON, pour les programmes (data/journal/)
            ecrire_evenement(settings.data_dir, evenement_source(nouvel_etat, bilan, maintenant))
            bilans[etat.source.name] = bilan

    logger.info(ligne_totaux(list(bilans.values())))
    ecrire_evenement(
        settings.data_dir,
        evenement_passage(list(bilans.values()), maintenant, time.perf_counter() - debut),
    )
    echecs = [nom for nom, b in bilans.items() if b.statut == "echec"]
    if echecs:
        raise RuntimeError(f"Sources en échec pendant ce passage : {', '.join(echecs)}")
    return {nom: asdict(b) for nom, b in bilans.items()}
