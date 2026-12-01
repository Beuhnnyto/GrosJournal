"""Données synthétiques pour tester le regroupement sans le vrai modèle de vecteurs.

Trois nuages de points nettement séparés (un par sujet, chacun avec son vocabulaire) et quelques
articles isolés. Un bon regroupement doit retrouver les trois sujets.
"""

import numpy as np

from gazette.themes import ArticleFenetre

DIMENSION = 384
VOCABULAIRES = [
    ["budget", "assemblée", "vote", "députés", "motion", "censure"],
    ["tempête", "vent", "rafales", "bretagne", "vigilance", "orange"],
    ["match", "ligue", "but", "victoire", "stade", "supporters"],
]
ISOLES = ["chat perdu jardin", "recette tarte pommes", "astronomie comète nuit"]
PAR_NUAGE = 15


def centre(n: int) -> np.ndarray:
    v = np.zeros(DIMENSION, dtype=np.float32)
    v[n] = 1.0
    return v


def trois_nuages(graine: int = 0) -> tuple[list[ArticleFenetre], dict[str, np.ndarray]]:
    rng = np.random.default_rng(graine)
    articles, vecteurs = [], {}
    for n, vocabulaire in enumerate(VOCABULAIRES):
        for i in range(PAR_NUAGE):
            mots = rng.choice(vocabulaire, size=4, replace=False)
            texte = " ".join(mots)
            article = ArticleFenetre(f"n{n}-{i:02d}", f"Source {i % 3}", texte, texte)
            v = centre(n) + rng.normal(0, 0.01, DIMENSION).astype(np.float32)
            articles.append(article)
            vecteurs[article.id] = v / np.linalg.norm(v)
    for i, texte in enumerate(ISOLES):
        article = ArticleFenetre(f"isole-{i}", "Source 0", texte, texte)
        v = rng.normal(0, 1, DIMENSION).astype(np.float32)
        articles.append(article)
        vecteurs[article.id] = v / np.linalg.norm(v)
    return articles, vecteurs


def nuage_de(article_id: str) -> int | None:
    """Le nuage d'origine d'un article synthétique (None pour un isolé)."""
    return int(article_id[1]) if article_id.startswith("n") else None


class EncodeurSynthetique:
    """Faux encodeur : le centre du nuage dont le texte emploie le vocabulaire, plus un peu de
    bruit ; un vecteur au hasard sinon. Compte les textes reçus."""

    def __init__(self, graine: int = 0):
        self.rng = np.random.default_rng(graine)
        self.textes_recus: list[str] = []

    def __call__(self, textes: list[str]) -> np.ndarray:
        self.textes_recus.extend(textes)
        lignes = []
        for texte in textes:
            nuages = [n for n, voc in enumerate(VOCABULAIRES) if any(m in texte for m in voc)]
            base = centre(nuages[0]) if nuages else self.rng.normal(0, 1, DIMENSION)
            lignes.append(base + self.rng.normal(0, 0.01, DIMENSION))
        return np.array(lignes, dtype=np.float32)
