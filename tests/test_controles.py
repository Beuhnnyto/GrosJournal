from gazette.controles import (
    ResultatControle,
    controle_fraicheur,
    controle_taux_rejet,
    controle_zero,
)


def test_controle_zero():
    assert controle_zero("C02_aucun_titre_vide", 0, "article(s) propre(s) au titre vide").ok
    resultat = controle_zero(
        "C01_aucune_date_future", 2, "article(s) propre(s) daté(s) dans le futur"
    )
    assert resultat == ResultatControle(
        "C01_aucune_date_future", False, 2, 0, "2 article(s) propre(s) daté(s) dans le futur"
    )


def test_taux_rejet():
    par_source = {"Ouest-France": (50, 46), "Le Monde": (40, 4), "Sud Ouest": (5, 5)}

    resultat = controle_taux_rejet(par_source, 0.8, 10)

    # Sud Ouest (100 %) n'est pas jugé : moins de 10 articles entrés sur 24 h
    assert resultat.ok is False
    assert resultat.valeur == 0.92
    assert resultat.seuil == 0.8
    assert resultat.message == "Ouest-France 92 % (46/50)"


def test_taux_rejet_sous_le_seuil():
    resultat = controle_taux_rejet({"Le Monde": (40, 4)}, 0.8, 10)
    assert (resultat.ok, resultat.valeur) == (True, 0.1)


def test_taux_rejet_aucune_source_qualifiee():
    resultat = controle_taux_rejet({"Sud Ouest": (5, 5)}, 0.8, 10)
    assert resultat.ok is True
    assert resultat.valeur == 0
    assert resultat.message == "aucune source avec au moins 10 articles sur 24 h"


def test_fraicheur():
    assert controle_fraicheur(0, 3).ok is False
    assert controle_fraicheur(0, 3).message == "aucun article collecté depuis 3 h"
    assert controle_fraicheur(3, 3).ok is True


def test_taux_rejet_ok_dit_quelle_source_est_la_plus_touchee():
    resultat = controle_taux_rejet({"Le Monde": (35, 2), "La Croix": (70, 0)}, 0.8, 10)
    assert resultat.ok is True
    assert resultat.message == "le plus haut : Le Monde 6 % (2/35)"
