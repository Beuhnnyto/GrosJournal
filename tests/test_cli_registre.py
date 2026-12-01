"""Commandes du registre et de la relecture contre un vrai PostgreSQL (fixture pg)."""

import os
from datetime import date
from pathlib import Path

import pytest

from gazette.cli import main
from gazette.db import enregistrer_evaluation, version_production
from gazette.evaluation import Verdict
from gazette.registre import proposer

YAML_A = (Path(__file__).parent.parent / "config" / "clustering.yaml").read_bytes()
YAML_B = YAML_A.replace(b"min_cluster_size: 4", b"min_cluster_size: 5")


@pytest.fixture
def env(pg, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", os.environ["TEST_DATABASE_URL"])
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    return pg


def test_retour_arriere_cli(env, capsys):
    proposer(env, YAML_A, "fichier local", None, None, "initialisation")
    proposer(env, YAML_B, "main@abc", "abc", "dnivaux", "dnivaux")
    env.commit()

    main(["retour-arriere", "--par", "liam", "--raison", "test du TD 6"])
    assert "version 1 en service" in capsys.readouterr().out
    main(["promouvoir", "2", "--par", "liam", "--raison", "retour à l'actuelle"])
    assert "version 2 en service" in capsys.readouterr().out

    main(["versions"])
    sortie = capsys.readouterr().out
    assert "production" in sortie and "retour_arriere" in sortie and "test du TD 6" in sortie
    assert version_production(env).version == 2


def test_retour_arriere_cli_sans_precedente(env):
    proposer(env, YAML_A, "fichier local", None, None, "initialisation")
    env.commit()

    with pytest.raises(SystemExit, match="pas de version précédente"):
        main(["retour-arriere"])


def test_relire_marque_revue(env, monkeypatch, capsys):
    v = proposer(env, YAML_A, "fichier local", None, None, "initialisation")
    env.execute(
        "INSERT INTO regroupements (run_id, jour, fenetre_debut, fenetre_fin, nb_articles,"
        " hash_entree, nb_themes, part_bruit, version) VALUES ('r1', '2026-12-01', now(), now(),"
        " 10, 'h', 1, 0.0, %s)",
        (v.version,),
    )
    theme = env.execute(
        "INSERT INTO themes (run_id, numero, nom, mots_cles, taille)"
        " VALUES ('r1', 0, 'budget', '{budget}', 10) RETURNING id"
    ).fetchone()[0]
    for i in range(10):
        env.execute(
            "INSERT INTO articles_propres (id, source, lien, titre, extrait, publie_le,"
            " date_estimee, chemin_brut, recupere_le, traite_le)"
            " VALUES (%s, 'S', '', %s, '', now(), false, '', now(), now())",
            (f"a{i}", f"titre {i}"),
        )
        env.execute(
            "INSERT INTO articles_themes (run_id, article_id, theme_id, probabilite)"
            " VALUES ('r1', %s, %s, 1.0)",
            (f"a{i}", theme),
        )
    enregistrer_evaluation(
        env, "r1", date(2026, 12, 1), v.version, Verdict("accepte", (), ()), {}, "e"
    )
    env.commit()
    reponses = iter(["o"] * 4 + ["n"] * 6)
    monkeypatch.setattr("builtins.input", lambda invite="": next(reponses))

    main(["relire", "2026-12-01", "--par", "liam"])

    verdict, raisons = env.execute(
        "SELECT verdict, raisons FROM evaluations WHERE run_id = 'r1'"
    ).fetchone()
    assert verdict == "revue"
    assert raisons == ["relecture : 4/10 bien placés"]
    assert env.execute("SELECT count(*) FROM relectures").fetchone()[0] == 10
    assert "4/10 bien placés" in capsys.readouterr().out
