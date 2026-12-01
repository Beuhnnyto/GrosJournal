"""Le SQL du TD 6 contre un vrai PostgreSQL (fixture pg : ignoré sans TEST_DATABASE_URL)."""

from datetime import date

import psycopg
import pytest
from conftest import garde_base_de_test

from gazette.db import (
    changer_statut,
    enregistrer_evaluation,
    historique_recent,
    inserer_version,
    jour_dernier_regroupement,
    jours_evalues,
    marquer_revue,
    version_par_empreinte,
    version_production,
    versions_promues,
)
from gazette.evaluation import Verdict


def test_fixture_refuse_base_reelle():
    with pytest.raises(pytest.fail.Exception, match="pas une base de test"):
        garde_base_de_test("postgresql://g:g@h:5432/gazette")
    garde_base_de_test("postgresql://g:g@h:5432/gazette_test")  # ne lève pas


def _version(conn, lettre: str) -> int:
    return inserer_version(conn, lettre * 64, {"umap": {}}, "umap: {}\n", "cli", None, None)


def test_inserer_et_promouvoir(pg):
    v1 = _version(pg, "a")

    assert version_par_empreinte(pg, "a" * 64).statut == "candidat"
    assert version_production(pg) is None
    changer_statut(pg, v1, "production", "promue", "liam", "premier essai")

    prod = version_production(pg)
    assert (prod.version, prod.statut, prod.par_qui, prod.parametres) == (
        v1,
        "production",
        "liam",
        {"umap": {}},
    )
    assert prod.promue_le is not None
    h = historique_recent(pg)[0]
    assert (h["version"], h["de_statut"], h["a_statut"], h["action"]) == (
        v1,
        "candidat",
        "production",
        "promue",
    )


def test_une_seule_production(pg):
    v1, v2 = _version(pg, "a"), _version(pg, "b")
    changer_statut(pg, v1, "production", "promue", "test", None)

    with pytest.raises(psycopg.errors.UniqueViolation):
        changer_statut(pg, v2, "production", "promue", "test", None)


def test_versions_promues_plus_recente_d_abord(pg):
    v1, v2 = _version(pg, "a"), _version(pg, "b")
    changer_statut(pg, v1, "production", "promue", "t", None)
    changer_statut(pg, v1, "retiree", "retiree", "t", None)
    changer_statut(pg, v2, "production", "promue", "t", None)

    assert versions_promues(pg) == [v2, v1]


def _evaluer(conn, run_id: str, jour: date, verdict="accepte", alertes=(), **metriques):
    enregistrer_evaluation(
        conn, run_id, jour, None, Verdict(verdict, (), tuple(alertes)), metriques, "e" * 64
    )


def test_jours_evalues(pg):
    _evaluer(pg, "r1", date(2026, 11, 29), nb_themes=10)
    _evaluer(pg, "r2", date(2026, 11, 29), "revue", ["part_bruit"], nb_themes=12)  # plus récent
    _evaluer(pg, "r3", date(2026, 11, 30), nb_themes=40)
    _evaluer(pg, "r4", date(2026, 12, 1), nb_themes=41)  # exclu : le jour même

    jours = jours_evalues(pg, date(2026, 12, 1), 7)

    assert [j.jour for j in jours] == [date(2026, 11, 30), date(2026, 11, 29)]
    assert jours[1].verdict == "revue"
    assert jours[1].alertes == ("part_bruit",)
    assert jours[1].metriques == {"nb_themes": 12}
    assert len(jours_evalues(pg, date(2026, 12, 1), 1)) == 1
    assert jour_dernier_regroupement(pg) == date(2026, 12, 1)  # recalés compris


def test_marquer_revue(pg):
    _evaluer(pg, "r1", date(2026, 12, 1))

    marquer_revue(pg, "r1", "relecture : 4/10 bien placés")

    verdict, raisons = pg.execute(
        "SELECT verdict, raisons FROM evaluations WHERE run_id = 'r1'"
    ).fetchone()
    assert verdict == "revue"
    assert raisons == ["relecture : 4/10 bien placés"]
