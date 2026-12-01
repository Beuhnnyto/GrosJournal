from datetime import UTC, datetime
from pathlib import Path

import pytest
from synthese import EncodeurSynthetique, trois_nuages

from gazette.clustering import charger_config
from gazette.modele_themes import NOM_MODELE
from gazette.regroupement import executer_run
from gazette.suivi import EXPERIENCE
from gazette.vecteurs import CacheMemoire

CHEMIN_CONFIG = Path(__file__).parent.parent / "config" / "clustering.yaml"
CONFIG = charger_config(CHEMIN_CONFIG)
MAINTENANT = datetime(2026, 12, 1, 6, 5, tzinfo=UTC)  # 7 h 05 à Paris


def _lancer(articles, cache, encodeur, **options):
    return executer_run(
        articles,
        cache,
        encodeur,
        CONFIG,
        maintenant=MAINTENANT,
        declencheur="test",
        config_path=CHEMIN_CONFIG,
        git_commit="abc1234",
        **options,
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
    assert {"themes.json", "affectations.csv", "clustering.yaml"} <= artefacts
    # le BERTopic est une version du registre, rattachée à ce run
    assert run.version_modele == "1"
    assert lu.data.tags["version_modele"] == "1"
    version = mlflow_local.MlflowClient().get_model_version(NOM_MODELE, "1")
    assert version.run_id == run.run_id
    for etape in ("vecteurs", "regroupement", "registre", "suivi"):
        assert lu.data.metrics[f"duree_{etape}_s"] >= 0

    # second run, mêmes articles : tout vient du cache, même entrée, mêmes thèmes
    encore = _lancer(articles, cache, EncodeurSynthetique(graine=99))
    assert encore.metriques["vecteurs_calcules"] == 0
    assert encore.hash_entree == run.hash_entree
    assert [(a.article_id, a.numero) for a in encore.regroupement.affectations] == [
        (a.article_id, a.numero) for a in run.regroupement.affectations
    ]
    assert encore.run_id != run.run_id
    assert encore.version_modele == "2"


def test_modele_rechargeable(mlflow_local, monkeypatch):
    """La version du registre se recharge et classe un texte, sans le vrai modèle de vecteurs."""
    import mlflow.pyfunc

    from gazette import modele_themes

    articles, _ = trois_nuages()
    encodeur = EncodeurSynthetique()
    run = _lancer(articles, CacheMemoire(), encodeur)
    charge = mlflow.pyfunc.load_model(f"models:/{NOM_MODELE}/{run.version_modele}")

    modele = charge.unwrap_python_model()
    assert isinstance(modele, modele_themes.ModeleThemes)
    modele.encodeur = _Encodeur(encodeur)  # pas de téléchargement de 470 Mo dans les tests
    article = articles[0]
    numero = next(a.numero for a in run.regroupement.affectations if a.article_id == article.id)
    sortie = charge.predict([article.texte])
    assert int(sortie["theme"].iloc[0]) == numero


class _Encodeur:
    """Habille l'encodeur synthétique avec l'interface `encode` de sentence-transformers."""

    def __init__(self, encodeur):
        self.encodeur = encodeur

    def encode(self, textes, normalize_embeddings=True):
        return self.encodeur(textes)


def test_markdown_themes(mlflow_local):
    from gazette.flows import markdown_themes

    articles, _ = trois_nuages()
    run = _lancer(articles, CacheMemoire(), EncodeurSynthetique())

    texte = markdown_themes(run, "http://127.0.0.1:5000/#/x")

    assert texte.startswith("# Thèmes du 01/12/2026")
    assert f"[run MLflow {run.run_id}](http://127.0.0.1:5000/#/x)" in texte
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


def test_executer_run_tag_version(mlflow_local):
    articles, _ = trois_nuages()

    run = _lancer(articles, CacheMemoire(), EncodeurSynthetique(), version=3)

    assert mlflow_local.get_run(run.run_id).data.tags["version"] == "3"


def test_markdown_verdict(mlflow_local):
    from dataclasses import replace

    from gazette.evaluation import Verdict
    from gazette.flows import markdown_themes

    articles, _ = trois_nuages()
    run = _lancer(articles, CacheMemoire(), EncodeurSynthetique())

    revue = replace(
        run, version=2, verdict=Verdict("revue", ("alerte : part_bruit 0.30 > 0.25",), ())
    )
    texte = markdown_themes(revue, "http://x")
    assert "verdict : **revue**, version 2" in texte
    assert "- alerte : part_bruit 0.30 > 0.25" in texte
    assert "| thème |" in texte

    recale = replace(run, version=2, verdict=Verdict("recale", ("nb_themes 3 < 5",), ()))
    texte = markdown_themes(recale, "http://x")
    assert "recalé : thèmes d'hier conservés" in texte
    assert "- nb_themes 3 < 5" in texte
    assert "| thème |" not in texte
