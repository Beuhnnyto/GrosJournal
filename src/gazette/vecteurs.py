"""Vecteurs des articles (TD 5) : un texte → 384 nombres qui en résument le sens.

Calculer un vecteur coûte (un modèle de langue tourne sur le processeur) ; un article ne change
pas une fois publié. Chaque vecteur est donc calculé une seule fois par modèle, puis relu dans le
cache (la table `embeddings`, voir db.CacheBase).
"""

from collections.abc import Callable
from typing import Protocol

import numpy as np

# une liste de textes → une matrice (n, d)
Encodeur = Callable[[list[str]], np.ndarray]


class CacheVecteurs(Protocol):
    def lire(self, ids: list[str], modele: str) -> dict[str, np.ndarray]: ...

    def ecrire(self, vecteurs: dict[str, np.ndarray], modele: str) -> None: ...


class CacheMemoire:
    """Cache en mémoire, pour les tests (même contrat que db.CacheBase)."""

    def __init__(self) -> None:
        self._vecteurs: dict[tuple[str, str], np.ndarray] = {}

    def lire(self, ids: list[str], modele: str) -> dict[str, np.ndarray]:
        return {i: self._vecteurs[(i, modele)] for i in ids if (i, modele) in self._vecteurs}

    def ecrire(self, vecteurs: dict[str, np.ndarray], modele: str) -> None:
        for i, v in vecteurs.items():
            self._vecteurs[(i, modele)] = v


def texte_article(titre: str, extrait: str) -> str:
    """Le texte vectorisé : le titre, puis l'extrait (déjà nettoyés au TD 4)."""
    if not extrait:
        return titre
    separateur = " " if titre.endswith((".", "?", "!", "…", ":")) else ". "
    return f"{titre}{separateur}{extrait}"


def normaliser(v: np.ndarray) -> np.ndarray:
    """Longueur 1 : la distance cosinus devient une simple distance. Un vecteur nul reste nul."""
    norme = np.linalg.norm(v)
    return (v / norme if norme else v).astype(np.float32)


def vectoriser(
    textes: dict[str, str], cache: CacheVecteurs, encodeur: Encodeur, modele: str
) -> tuple[dict[str, np.ndarray], int]:
    """Les vecteurs de tous les `textes` ({id: texte}) ; et combien ont été calculés ici.

    Seuls les articles absents du cache pour ce `modele` passent dans l'encodeur.
    """
    ids = list(textes)
    vecteurs = cache.lire(ids, modele)
    manquants = [i for i in ids if i not in vecteurs]
    if manquants:
        matrice = encodeur([textes[i] for i in manquants])
        nouveaux = {i: normaliser(np.asarray(v)) for i, v in zip(manquants, matrice, strict=True)}
        cache.ecrire(nouveaux, modele)
        vecteurs.update(nouveaux)
    return vecteurs, len(manquants)


def encodeur_st(nom: str, revision: str) -> Encodeur:
    """Le vrai encodeur (sentence-transformers), chargé au premier texte à encoder.

    Rien n'est chargé à la création : si le run échoue avant (MLflow injoignable) ou si tout est
    déjà en cache, le modèle n'est ni téléchargé ni lu. Au premier besoin, il est téléchargé dans
    HF_HOME (un volume Docker), puis relu de là les fois suivantes.
    """
    charge = []

    def encoder(textes: list[str]) -> np.ndarray:
        if not charge:
            from sentence_transformers import SentenceTransformer

            charge.append(SentenceTransformer(nom, revision=revision, device="cpu"))
        return charge[0].encode(
            textes, batch_size=32, normalize_embeddings=True, convert_to_numpy=True
        )

    return encoder
