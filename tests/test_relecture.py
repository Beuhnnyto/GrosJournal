from gazette.relecture import bilan, insuffisante, poser_questions

ECHANTILLON = [
    {
        "article_id": "a",
        "theme_id": 3,
        "titre": "Budget voté",
        "source": "Le Monde",
        "nom": "budget",
    },
    {"article_id": "b", "theme_id": None, "titre": "Chat perdu", "source": "Ouest", "nom": None},
]


def test_bilan():
    assert bilan(["o", "n", "?", "o"]) == (2, 3)  # « ? » ne compte ni pour ni contre
    assert bilan([]) == (0, 0)


def test_insuffisante():
    # seuil 6 sur 10 : proportion sur les réponses o/n
    assert insuffisante(4, 10, bien_places_min=6, taille=10)
    assert not insuffisante(6, 10, bien_places_min=6, taille=10)
    assert not insuffisante(5, 8, bien_places_min=6, taille=10)  # 62 % ≥ 60 %
    assert not insuffisante(0, 0, bien_places_min=6, taille=10)  # que des « ? » : rien à dire


def test_poser_questions_redemande_si_reponse_invalide():
    reponses = iter(["peut-être", "O", "n"])
    affiche: list[str] = []

    lignes = poser_questions(ECHANTILLON, lambda invite: next(reponses), affiche.append)

    assert lignes == [("a", 3, "o"), ("b", None, "n")]
    assert any("bruit" in ligne for ligne in affiche)  # l'article sans thème est annoncé
