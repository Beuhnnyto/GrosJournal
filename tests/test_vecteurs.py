import numpy as np

from gazette.vecteurs import CacheMemoire, encodeur_st, texte_article, vectoriser

MODELE = "faux-modele@abc"


class FauxEncodeur:
    """Renvoie des vecteurs NON normés et note ce qu'on lui a demandé."""

    def __init__(self):
        self.appels: list[list[str]] = []

    def __call__(self, textes: list[str]) -> np.ndarray:
        self.appels.append(list(textes))
        return np.array([[len(t), 1.0, 2.0] for t in textes], dtype=np.float32)


def _textes(n: int) -> dict[str, str]:
    return {f"id{i:02d}": "article numéro " + "x" * i for i in range(n)}


def test_dix_articles():
    cache, encodeur = CacheMemoire(), FauxEncodeur()

    vecteurs, calcules = vectoriser(_textes(10), cache, encodeur, MODELE)

    assert calcules == 10
    assert sorted(vecteurs) == sorted(_textes(10))
    for v in vecteurs.values():
        assert abs(np.linalg.norm(v) - 1) < 1e-6

    # second passage : tout vient du cache, le modèle n'est même pas appelé
    encore, calcules = vectoriser(_textes(10), cache, encodeur, MODELE)
    assert calcules == 0
    assert len(encodeur.appels) == 1
    for cle, v in vecteurs.items():
        np.testing.assert_array_equal(encore[cle], v)

    # un onzième article : seul lui est calculé
    onze = _textes(11)
    tous, calcules = vectoriser(onze, cache, encodeur, MODELE)
    assert calcules == 1
    assert encodeur.appels[-1] == [onze["id10"]]
    assert len(tous) == 11


def test_un_modele_ne_sert_pas_l_autre():
    cache = CacheMemoire()
    vectoriser(_textes(10), cache, FauxEncodeur(), "m@a")

    _, calcules = vectoriser(_textes(10), cache, FauxEncodeur(), "m@b")

    assert calcules == 10


def test_encodeur_st_ne_charge_le_modele_qu_au_besoin(monkeypatch):
    import sentence_transformers

    charges = []

    class FauxModele:
        def __init__(self, nom, revision, device):
            charges.append((nom, revision, device))

        def encode(self, textes, **options):
            return np.ones((len(textes), 3), dtype=np.float32)

    monkeypatch.setattr(sentence_transformers, "SentenceTransformer", FauxModele)

    encodeur = encodeur_st("m", "r1")
    assert charges == []  # rien de chargé (ni téléchargé) tant qu'il n'y a rien à encoder

    assert encodeur(["a", "b"]).shape == (2, 3)
    encodeur(["c"])
    assert charges == [("m", "r1", "cpu")]  # chargé une seule fois


def test_texte_article():
    assert texte_article("Titre", "Extrait") == "Titre. Extrait"
    assert texte_article("Titre ?", "Extrait") == "Titre ? Extrait"
    assert texte_article("Titre", "") == "Titre"
