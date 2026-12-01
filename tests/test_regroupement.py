from datetime import UTC, datetime
from pathlib import Path

import pytest
from synthese import EncodeurSynthetique, trois_nuages

from gazette.clustering import charger_config
from gazette.regroupement import executer_run
from gazette.suivi import EXPERIENCE
from gazette.vecteurs import CacheMemoire

CHEMIN_CONFIG = Path(__file__).parent.parent / "config" / "clustering.yaml"
CONFIG = charger_config(CHEMIN_CONFIG)
MAINTENANT = datetime(2026, 12, 1, 6, 5, tzinfo=UTC)  # 7 h 05 à Paris


def _lancer(articles, cache, encodeur):
    return executer_run(
        articles,
        cache,
        encodeur,
        CONFIG,
        maintenant=MAINTENANT,
        declencheur="test",
        config_path=CHEMIN_CONFIG,
        git_commit="abc1234",
    )


def _runs(mlflow):
    experience = mlflow.get_experiment_by_name(EXPERIENCE)
    if experience is None:
        return []
    return mlflow.MlflowClient().search_runs([experience.experiment_id])


def test_executer_run(mlflow_local):
    articles, _ = trois_nuages()
    cache = CacheMemoire()

    run = _lancer(articles, cache, EncodeurSynthetique())

    assert run.metriques["nb_themes"] == 3
    assert run.metriques["vecteurs_calcules"] == len(articles)
    assert run.jour.isoformat() == "2026-12-01"
    assert run.fenetre_fin == MAINTENANT
    assert (run.fenetre_fin - run.fenetre_debut).total_seconds() == 24 * 3600
    lu = mlflow_local.get_run(run.run_id)
    assert lu.info.status == "FINISHED"
    assert lu.info.run_name == "themes-2026-12-01"
    assert lu.data.tags["declencheur"] == "test"
    assert lu.data.tags["git_commit"] == "abc1234"
    artefacts = {a.path for a in mlflow_local.MlflowClient().list_artifacts(run.run_id)}
    assert {"themes.json", "affectations.csv", "clustering.yaml", "modele"} <= artefacts

    # second run, mêmes articles : tout vient du cache, même entrée, mêmes thèmes
    encore = _lancer(articles, cache, EncodeurSynthetique(graine=99))
    assert encore.metriques["vecteurs_calcules"] == 0
    assert encore.hash_entree == run.hash_entree
    assert [(a.article_id, a.numero) for a in encore.regroupement.affectations] == [
        (a.article_id, a.numero) for a in run.regroupement.affectations
    ]
    assert encore.run_id != run.run_id


def test_markdown_themes(mlflow_local):
    from gazette.flows import markdown_themes

    articles, _ = trois_nuages()
    run = _lancer(articles, CacheMemoire(), EncodeurSynthetique())

    texte = markdown_themes(run, "http://localhost:5000/#/x")

    assert texte.startswith("# Thèmes du 01/12/2026")
    assert f"[run MLflow {run.run_id}](http://localhost:5000/#/x)" in texte
    assert texte.count("\n| ") == 1 + len(run.regroupement.themes)  # en-tête + un par thème


def test_trop_peu_d_articles(mlflow_local):
    articles, _ = trois_nuages()

    trop_peu = articles[: CONFIG.min_articles - 1]
    assert _lancer(trop_peu, CacheMemoire(), EncodeurSynthetique()) is None
    assert _runs(mlflow_local) == []


def test_plantage_marque_failed(mlflow_local):
    articles, _ = trois_nuages()

    def encodeur_casse(textes):
        raise RuntimeError("modèle introuvable")

    with pytest.raises(RuntimeError, match="modèle introuvable"):
        _lancer(articles, CacheMemoire(), encodeur_casse)

    [run] = _runs(mlflow_local)
    assert run.info.status == "FAILED"


def test_mlflow_injoignable(mlflow_local, monkeypatch):
    monkeypatch.setenv("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "0")
    monkeypatch.setenv("MLFLOW_HTTP_REQUEST_TIMEOUT", "2")
    mlflow_local.set_tracking_uri("http://127.0.0.1:9")  # personne n'écoute sur ce port
    articles, _ = trois_nuages()
    encodeur = EncodeurSynthetique()

    with pytest.raises(Exception):  # noqa: B017 — MlflowException ou erreur réseau
        _lancer(articles, CacheMemoire(), encodeur)

    # rien n'a été calculé : on sait que le traçage est impossible AVANT de travailler
    assert encodeur.textes_recus == []
