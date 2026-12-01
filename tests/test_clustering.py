from pathlib import Path

import pytest

from gazette.clustering import charger_config, config_depuis_octets

FICHIER = Path(__file__).parent.parent / "config" / "clustering.yaml"


def _variante(tmp_path, avant: str, apres: str) -> Path:
    texte = FICHIER.read_text(encoding="utf-8")
    assert avant in texte
    chemin = tmp_path / "clustering.yaml"
    chemin.write_text(texte.replace(avant, apres), encoding="utf-8")
    return chemin


def test_charge_le_fichier_du_depot():
    config = charger_config(FICHIER)

    assert config.heure == 7
    assert config.fenetre_heures == 24
    assert config.min_articles == 20
    assert config.umap["random_state"] == 42
    # figé : les versions futures d'UMAP changeront d'algorithme par défaut (autres thèmes)
    assert config.umap["compatibility_layout"] is True
    assert config.hdbscan["min_cluster_size"] == 4
    assert config.modele.endswith("@e8f8c211226b894fcb81acc59f3b34ba3efd5f42")
    assert len(config.empreinte) == 64


def test_aplatir():
    plat = charger_config(FICHIER).aplatir()

    assert plat["umap.n_neighbors"] == 15
    assert plat["planification.heure"] == 7
    assert plat["modele.revision"] == "e8f8c211226b894fcb81acc59f3b34ba3efd5f42"


def test_refuse_cle_inconnue(tmp_path):
    chemin = _variante(tmp_path, "  random_state: 42", "  random_state: 42\n  n_epochs: 5")
    with pytest.raises(ValueError, match="umap.n_epochs : clé inconnue"):
        charger_config(chemin)


def test_refuse_cle_manquante(tmp_path):
    chemin = _variante(tmp_path, "  min_samples: 2", "")
    with pytest.raises(ValueError, match="hdbscan.min_samples : manquant"):
        charger_config(chemin)


def test_refuse_type(tmp_path):
    chemin = _variante(tmp_path, "min_articles: 20", 'min_articles: "vingt"')
    with pytest.raises(ValueError, match="planification.min_articles : entier attendu"):
        charger_config(chemin)


def test_refuse_booleen_mal_ecrit(tmp_path):
    chemin = _variante(tmp_path, "compatibility_layout: true", "compatibility_layout: 1")
    with pytest.raises(ValueError, match="umap.compatibility_layout : booléen attendu"):
        charger_config(chemin)


def test_l_empreinte_suit_le_fichier(tmp_path):
    chemin = _variante(tmp_path, "min_cluster_size: 4", "min_cluster_size: 5")
    assert charger_config(chemin).empreinte != charger_config(FICHIER).empreinte


def test_config_depuis_octets_meme_config():
    # le registre (TD 6) garde le YAML en texte : la config doit s'en reconstruire à l'identique
    assert config_depuis_octets(FICHIER.read_bytes()) == charger_config(FICHIER)


def test_taille_min_theme_suit_le_volume():
    config = charger_config(FICHIER)

    assert config.hdbscan["min_cluster_fraction"] == 0.025
    assert config.taille_min_theme(332) == 8  # 2,5 % d'une journée pleine
    assert config.taille_min_theme(186) == 5
    assert config.taille_min_theme(77) == 4  # jamais moins que min_cluster_size


def test_ancienne_version_sans_fraction(tmp_path):
    """Une version du registre d'avant le TD 6 n'a pas la clé : elle reste lisible (retour
    arrière possible), avec l'ancien comportement (taille fixe)."""
    texte = FICHIER.read_text(encoding="utf-8")
    debut = texte.index("  min_cluster_fraction:")
    fin = texte.index("  min_samples:")
    ancienne = (texte[:debut] + texte[fin:]).encode("utf-8")

    config = config_depuis_octets(ancienne)

    assert config.hdbscan["min_cluster_fraction"] == 0.0
    assert config.taille_min_theme(332) == 4
