"""Un run de regroupement, assemblé : vecteurs → BERTopic → métriques → MLflow (TD 5).

`executer_run` n'a ni Prefect ni base : les tests lui donnent un cache en mémoire et un faux
encodeur. `regrouper_depuis_base` est la colle commune au flow (flows.py) et à la commande
`gazette regrouper` : vrais articles, vrai cache (db.CacheBase), vrai modèle.
"""

import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

import mlflow
import psycopg

from gazette.clustering import ConfigRegroupement
from gazette.config import Settings
from gazette.db import (
    CacheBase,
    articles_fenetre,
    enregistrer_regroupement,
    prendre_verrou_regroupement,
)
from gazette.rapport import jour_paris
from gazette.suivi import EXPERIENCE, journaliser
from gazette.themes import ArticleFenetre, RunTermine, hash_entree, metriques, regrouper
from gazette.vecteurs import CacheVecteurs, Encodeur, encodeur_st, vectoriser

LIEN_INTERNE, LIEN_PC = "http://mlflow:5000", "http://localhost:5000"


class RegroupementEnCours(RuntimeError):
    """Un autre regroupement tourne déjà : on ne lance pas le second."""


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
        textes = {a.id: a.texte for a in articles}
        vecteurs, calcules = vectoriser(textes, cache, encodeur, config.modele)
        regroupement = regrouper(articles, vecteurs, config)
        mesures = metriques(regroupement.affectations, vecteurs)
        mesures["vecteurs_calcules"] = calcules
        mesures["duree_s"] = round(time.perf_counter() - debut_chrono, 1)
        with tempfile.TemporaryDirectory() as dossier:
            # sans les poids du modèle de vecteurs : seulement son nom (révision dans le run)
            regroupement.modele.save(
                dossier,
                serialization="safetensors",
                save_ctfidf=True,
                save_embedding_model=config.modele_nom,  # le nom seulement, pas les poids
            )
            journaliser(
                regroupement,
                articles,
                config,
                config_path,
                mesures,
                debut,
                maintenant,
                hash_,
                Path(dossier),
            )
    return RunTermine(
        run_id=run.info.run_id,
        jour=jour,
        fenetre_debut=debut,
        fenetre_fin=maintenant,
        hash_entree=hash_,
        regroupement=regroupement,
        metriques=mesures,
    )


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
        articles = articles_fenetre(conn, debut, maintenant)
        if len(articles) < config.min_articles:
            return None, len(articles)
        run = executer_run(
            articles,
            CacheBase(conn),
            encodeur_st(config.modele_nom, config.modele_revision),
            config,
            maintenant=maintenant,
            declencheur=declencheur,
            config_path=settings.clustering_path,
            git_commit=settings.git_commit,
        )
        # écrit APRÈS la fin du run MLflow : pas de thèmes en base sans run tracé
        enregistrer_regroupement(conn, run)
    return run, len(articles)


def lien_run(tracking_uri: str, run_id: str) -> str:
    """L'adresse du run dans l'interface MLflow, ouvrable depuis ce PC."""
    experience = mlflow.get_run(run_id).info.experiment_id
    base = tracking_uri.rstrip("/").replace(LIEN_INTERNE, LIEN_PC)
    return f"{base}/#/experiments/{experience}/runs/{run_id}"
