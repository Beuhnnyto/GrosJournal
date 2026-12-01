from dataclasses import replace
from datetime import date
from pathlib import Path

import numpy as np
import pytest
from synthese import trois_nuages

from gazette.cli import main
from gazette.clustering import charger_config
from gazette.evaluation import charger_evaluation
from gazette.instantane import (
    Instantane,
    ecrire_instantane,
    evaluer_instantane,
    lire_instantane,
    resume_markdown,
)

RACINE = Path(__file__).parent.parent
CONFIG = charger_config(RACINE / "config" / "clustering.yaml")
CONFIG_EVAL = charger_evaluation(RACINE / "config" / "evaluation.yaml")


def _instantane(modele: str = CONFIG.modele) -> Instantane:
    articles, vecteurs = trois_nuages()
    ids = [a.id for a in reversed(articles)]  # dans le désordre : evaluer_instantane trie
    return Instantane(date(2026, 11, 30), ids, np.vstack([vecteurs[i] for i in ids]), modele)


def test_aller_retour_instantane(tmp_path):
    inst = _instantane()
    chemin = tmp_path / "instantane.npz"

    ecrire_instantane(chemin, inst)
    lu = lire_instantane(chemin)

    assert (lu.jour, lu.ids, lu.modele) == (inst.jour, inst.ids, inst.modele)
    assert lu.vecteurs.dtype == np.float32
    assert np.allclose(lu.vecteurs, inst.vecteurs)


def test_aucun_texte_dans_l_instantane(tmp_path):
    chemin = tmp_path / "instantane.npz"
    ecrire_instantane(chemin, _instantane())
    with np.load(chemin) as fichier:
        assert set(fichier.files) == {"jour", "ids", "vecteurs", "modele"}


def test_evaluer_trois_nuages():
    # trois nuages égaux : 3 thèmes, le plus gros = 35 % ; on relâche les deux seuils concernés
    recale = {**CONFIG_EVAL.recale, "nb_themes_min": 2, "part_plus_gros_theme_max": 0.5}
    souple = replace(CONFIG_EVAL, recale=recale, alerte={})

    mesures, verdict = evaluer_instantane(_instantane(), CONFIG, souple)

    assert mesures["nb_themes"] == 3
    assert verdict.statut == "accepte"
    texte = resume_markdown(_instantane(), mesures, verdict)
    assert "accepte" in texte and "30/11/2026" in texte


def test_evaluer_autre_modele():
    with pytest.raises(ValueError, match="instantané fait avec autre@1"):
        evaluer_instantane(_instantane("autre@1"), CONFIG, CONFIG_EVAL)


def test_lire_instantane_illisible(tmp_path):
    chemin = tmp_path / "x.npz"
    chemin.write_bytes(b"pas un npz")
    with pytest.raises(ValueError, match="instantané illisible"):
        lire_instantane(chemin)


def _evaluer(tmp_path, inst: Instantane | None, monkeypatch) -> int:
    chemin = tmp_path / "instantane.npz"
    if inst is not None:
        ecrire_instantane(chemin, inst)
    resume = tmp_path / "resume.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(resume))
    with pytest.raises(SystemExit) as fin:
        main(["evaluer", "--instantane", str(chemin)])
    return fin.value.code


def test_evaluer_recale_code_1(tmp_path, monkeypatch):
    # trois nuages = 3 thèmes < nb_themes_min 5 du dépôt
    assert _evaluer(tmp_path, _instantane(), monkeypatch) == 1
    assert "recale" in (tmp_path / "resume.md").read_text(encoding="utf-8")


def test_evaluer_instantane_invalide(tmp_path, monkeypatch):
    assert _evaluer(tmp_path, None, monkeypatch) == 2  # absent
    assert _evaluer(tmp_path, _instantane("autre@1"), monkeypatch) == 2  # autre modèle
