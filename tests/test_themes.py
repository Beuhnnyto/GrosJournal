import random
from collections import Counter
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path

import numpy as np
import pytest
from synthese import ISOLES, PAR_NUAGE, VOCABULAIRES, centre, nuage_de, trois_nuages

from gazette.clustering import charger_config
from gazette.themes import (
    Affectation,
    ArticleFenetre,
    Theme,
    affectations_depuis,
    assembler,
    doit_regrouper,
    grouper,
    hash_entree,
    metriques,
    regrouper,
)

CONFIG = charger_config(Path(__file__).parent.parent / "config" / "clustering.yaml")


@pytest.fixture(scope="module")
def resultat():
    articles, vecteurs = trois_nuages()
    return articles, vecteurs, regrouper(articles, vecteurs, CONFIG)


def _sans_accents(mot: str) -> str:
    import unicodedata

    return unicodedata.normalize("NFKD", mot).encode("ascii", "ignore").decode()


def test_regrouper_trois_nuages(resultat):
    articles, _, r = resultat

    assert len(r.themes) == 3
    for theme in r.themes:
        assert PAR_NUAGE - 2 <= theme.taille <= PAR_NUAGE + 2
    par_numero = {a.article_id: a.numero for a in r.affectations}
    assert set(par_numero) == {a.id for a in articles}
    for theme in r.themes:
        # le nuage le plus représenté dans ce thème donne le vocabulaire attendu dans son nom
        origine = Counter(
            nuage_de(i) for i, n in par_numero.items() if n == theme.numero
        ).most_common(1)[0][0]
        attendus = {_sans_accents(m) for m in VOCABULAIRES[origine]}
        assert set(theme.nom.split(" · ")) & attendus, theme.nom
        assert len(theme.mots_cles) <= CONFIG.mots_cles
    # les isolés existent bien dans l'entrée ; UMAP les rattache souvent au nuage le plus proche
    assert all(f"isole-{i}" in par_numero for i in range(len(ISOLES)))


def test_assembler_le_bruit():
    ordre = [ArticleFenetre(i, "S", "t", "t") for i in ["a", "b", "c", "d"]]
    mots = {0: ["budget", "vote", "deputes", "motion"]}

    themes, affectations = assembler(ordre, [0, -1, 0, 0], [0.9, 0.0, 0.81234, 1.0], mots, CONFIG)

    cles = ("budget", "vote", "deputes", "motion")
    assert themes == [Theme(0, "budget · vote · deputes", cles, 3)]
    assert [a.numero for a in affectations] == [0, None, 0, 0]
    assert affectations[2].probabilite == 0.8123


def test_accents_retires_pas_supprimes(resultat):
    # vu le 01/12 sur les vrais titres : « présidentielle » devenait « prsidentielle » (BERTopic
    # en mode anglais supprime tout caractère non ASCII avant le nommage)
    _, _, r = resultat
    vocabulaire = {_sans_accents(m) for voc in VOCABULAIRES for m in voc}
    mots = {m for t in r.themes for cle in t.mots_cles for m in cle.split()}
    assert "deputes" in mots  # « députés » : l'accent est retiré, la lettre reste
    assert mots <= vocabulaire, mots - vocabulaire


def test_noms_sans_accents(resultat):
    _, _, r = resultat
    mots = {m for t in r.themes for m in t.mots_cles}
    tous = " ".join(mots)
    assert tous == _sans_accents(tous)
    # les lettres accentuées sont désaccentuées, pas supprimées (« tempête » → « tempete » et non
    # « tempte » : c'est ce que fait BERTopic avec language="english", sa valeur par défaut)
    assert {"tempete", "deputes", "assemblee"} <= mots
    assert not {"tempte", "dputs", "assemble"} & mots


def test_noms_sans_mois_ni_nombres():
    """Des mots présents dans TOUT un nuage, donc très distinctifs, mais qui ne disent pas le
    sujet : ils ne doivent jamais nommer un thème (« novembre · deux · famille », run v7)."""
    articles, vecteurs = trois_nuages()
    bavards = [
        replace(a, texte=f"{a.texte} novembre deux 2027 1er matin pres")
        if a.id.startswith("n0")
        else a
        for a in articles
    ]

    r = regrouper(bavards, vecteurs, CONFIG)

    mots = {m for t in r.themes for cle in t.mots_cles for m in cle.split()}
    assert not {"novembre", "deux", "2027", "1er", "matin", "pres"} & mots
    assert {"budget", "deputes"} & mots  # le vrai sujet du nuage reste nommé


def test_regrouper_reproductible(resultat):
    articles, vecteurs, r = resultat
    melange = articles[:]
    random.Random(1).shuffle(melange)

    encore = regrouper(melange, vecteurs, CONFIG)

    assert [(a.article_id, a.numero) for a in encore.affectations] == [
        (a.article_id, a.numero) for a in r.affectations
    ]
    assert [t.nom for t in encore.themes] == [t.nom for t in r.themes]


def test_hash_entree():
    a = ArticleFenetre("a", "Le Monde", "t", "Un texte")
    b = ArticleFenetre("b", "La Croix", "t", "Un autre")

    assert hash_entree([a, b]) == hash_entree([b, a])
    assert len(hash_entree([a, b])) == 64
    modifie = ArticleFenetre("b", "La Croix", "t", "Un autrE")
    assert hash_entree([a, modifie]) != hash_entree([a, b])


def _vecteurs_separes(labels):
    return {f"a{i}": centre(n if n is not None else 9) for i, n in enumerate(labels)}


def _affectations(labels):
    return [Affectation(f"a{i}", n, 1.0) for i, n in enumerate(labels)]


def test_metriques():
    labels = [0, 0, 0, 1, 1, None]

    m = metriques(_affectations(labels), _vecteurs_separes(labels))

    assert m["nb_articles"] == 6
    assert m["nb_themes"] == 2
    assert m["taille_mediane"] == 2.5
    assert m["part_bruit"] == round(1 / 6, 4)
    assert 0 < m["silhouette"] <= 1


def test_metriques_tout_en_bruit():
    labels = [None, None, None]

    m = metriques(_affectations(labels), _vecteurs_separes(labels))

    assert (m["nb_themes"], m["taille_mediane"], m["part_bruit"]) == (0, 0, 1.0)
    assert m["part_plus_gros_theme"] == 0.0
    assert "silhouette" not in m


def test_metriques_un_seul_theme():
    labels = [0, 0, 0, None]
    assert "silhouette" not in metriques(_affectations(labels), _vecteurs_separes(labels))


def _utc(jour: int, heure: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, jour, heure, minute, tzinfo=UTC)


def test_doit_regrouper():
    # décembre : Paris = UTC+1
    assert doit_regrouper(_utc(1, 5, 59), None, 7) is False  # 6 h 59 à Paris
    assert doit_regrouper(_utc(1, 6, 0), None, 7) is True  # 7 h 00
    assert doit_regrouper(_utc(1, 10), date(2026, 12, 1), 7) is False  # déjà fait aujourd'hui
    assert doit_regrouper(_utc(2, 6, 30), date(2026, 12, 1), 7) is True  # nouveau jour
    # 0 h 30 le 2 à Paris : nouveau jour, mais avant 7 h
    assert doit_regrouper(_utc(1, 23, 30), date(2026, 12, 1), 7) is False


def test_vecteurs_normes_du_fichier_synthese():
    _, vecteurs = trois_nuages()
    assert all(abs(np.linalg.norm(v) - 1) < 1e-5 for v in vecteurs.values())


def test_metriques_plus_gros_theme():
    labels = [0, 0, 0, 1, None]
    m = metriques(_affectations(labels), _vecteurs_separes(labels))
    assert m["part_plus_gros_theme"] == 0.75  # 3 articles sur les 4 classés


def test_grouper_comme_bertopic(resultat):
    # la CI n'a que les vecteurs (pas les textes) : grouper doit donner la même partition que
    # BERTopic, à la numérotation près (BERTopic renumérote ses thèmes par taille)
    articles, vecteurs, r = resultat
    ordre = sorted(a.id for a in articles)

    etiquettes = grouper(np.vstack([vecteurs[i] for i in ordre]), CONFIG)

    bertopic = {a.article_id: a.numero for a in r.affectations}
    paires = {(e, bertopic[i]) for e, i in zip(etiquettes, ordre, strict=True)}
    assert len({e for e, _ in paires}) == len(paires) == len({b for _, b in paires})
    assert len(set(etiquettes) - {-1}) == 3


def test_affectations_depuis():
    a = affectations_depuis(["x", "y"], [2, -1])
    assert a == [Affectation("x", 2, 1.0), Affectation("y", None, 1.0)]
