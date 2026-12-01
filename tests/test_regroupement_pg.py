"""Le run complet contre un vrai PostgreSQL : registre, verdict, écriture conditionnelle (TD 6)."""

import logging
import os
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from synthese import EncodeurSynthetique, trois_nuages

from gazette import regroupement
from gazette.config import Settings
from gazette.db import jour_dernier_regroupement, themes_du_jour
from gazette.evaluation import charger_evaluation
from gazette.registre import RegistreErreur
from gazette.regroupement import regrouper_depuis_base

RACINE = Path(__file__).parent.parent
MAINTENANT = datetime(2026, 12, 1, 6, 5, tzinfo=UTC)  # 7 h 05 à Paris
# trois nuages → 3 thèmes : on abaisse nb_themes_min pour un run accepté
CONFIG_EVAL = replace(
    charger_evaluation(RACINE / "config" / "evaluation.yaml"),
    recale={
        "part_bruit_max": 0.4,
        "part_plus_gros_theme_max": 0.5,
        "nb_themes_min": 2,
        "silhouette_min": 0.0,
    },
    alerte={},
)
CONFIG_EVAL_STRICTE = replace(CONFIG_EVAL, recale={**CONFIG_EVAL.recale, "nb_themes_min": 10})


@pytest.fixture
def base(pg, mlflow_local, monkeypatch):
    """Les articles des trois nuages en base, un faux encodeur, des réglages pointant sur pg."""
    articles, _ = trois_nuages()
    with pg.cursor() as cur:
        for a in articles:
            cur.execute(
                "INSERT INTO articles_propres (id, source, lien, titre, extrait, publie_le,"
                " date_estimee, chemin_brut, recupere_le, traite_le)"
                " VALUES (%s, %s, '', %s, %s, %s, false, '', %s, %s)",
                (
                    a.id,
                    a.source,
                    a.titre,
                    a.texte,
                    MAINTENANT - timedelta(hours=1),
                    MAINTENANT,
                    MAINTENANT,
                ),
            )
    pg.commit()
    monkeypatch.setattr(regroupement, "encodeur_st", lambda nom, rev: EncodeurSynthetique())
    import mlflow

    return replace(
        Settings.from_env(),
        database_url=os.environ["TEST_DATABASE_URL"],  # pg.info.dsn cache le mot de passe
        clustering_path=RACINE / "config" / "clustering.yaml",
        mlflow_tracking_uri=mlflow.get_tracking_uri(),
        evaluation_path=RACINE / "config" / "evaluation.yaml",
        config_depuis=None,
    )


def test_run_accepte_ecrit_les_themes(base, pg):
    run, nb = regrouper_depuis_base(base, CONFIG_EVAL, MAINTENANT, "test")

    assert run.verdict.statut == "accepte"
    assert run.version == 1
    lu, themes = themes_du_jour(pg)
    assert lu["version"] == 1 and len(themes) == 3


def test_run_recale_n_ecrit_rien(base, pg, mlflow_local):
    run, _ = regrouper_depuis_base(base, CONFIG_EVAL_STRICTE, MAINTENANT, "test")

    assert run.verdict.statut == "recale"
    assert themes_du_jour(pg) is None  # les thèmes d'hier (aucun ici) restent
    assert jour_dernier_regroupement(pg) == date(2026, 12, 1)  # le jour a eu son run
    tags = mlflow_local.get_run(run.run_id).data.tags
    assert tags["verdict"] == "recale"
    assert "nb_themes 3 < 10" in tags["raisons"]


def test_synchro_github_en_panne(base, pg, monkeypatch, caplog):
    regrouper_depuis_base(base, CONFIG_EVAL, MAINTENANT, "test")  # v1 depuis le fichier

    def en_panne(source, client, **_):
        raise RegistreErreur("GitHub a répondu 403")

    monkeypatch.setattr(regroupement, "lire_main", en_panne)
    serveur = replace(base, config_depuis="github:a/b@main")
    with caplog.at_level(logging.WARNING, logger="gazette.regroupement"):
        # une heure plus tard : les articles (publiés à MAINTENANT - 1 h) restent dans la fenêtre
        run, _ = regrouper_depuis_base(
            serveur, CONFIG_EVAL, MAINTENANT + timedelta(hours=1), "test"
        )

    assert run is not None
    assert run.version == 1  # on continue avec la version en service
    assert "GitHub a répondu 403" in caplog.text
