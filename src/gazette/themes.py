"""Regroupement des articles du jour en thèmes nommés (TD 5), avec BERTopic.

BERTopic enchaîne trois étapes sur des vecteurs déjà calculés (voir vecteurs.py) :
- UMAP réduit les 384 dimensions à quelques-unes (seule étape au hasard : graine fixée) ;
- HDBSCAN forme les groupes, et laisse en « bruit » ce qui n'entre dans aucun ;
- c-TF-IDF nomme chaque groupe avec les mots qui le distinguent des autres.
Pas de Prefect, pas de base, pas de MLflow ici : regroupement.py assemble le tout.
"""

import hashlib
import statistics
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

import numpy as np

from gazette.clustering import ConfigRegroupement
from gazette.normalisation import MOTS_VIDES
from gazette.rapport import PARIS, jour_paris

# Les mots vides du TD 4, plus des mots fréquents dans les titres qui ne disent rien du sujet.
# Sans accents : le CountVectorizer retire les accents avant de les comparer.
# fmt: off
MOTS_VIDES_THEMES = sorted(MOTS_VIDES | {
    "je", "tu", "nous", "vous", "lui", "eux", "me", "te", "mon", "ma", "mes", "ton", "ta", "tes",
    "notre", "nos", "votre", "vos", "dont", "mais", "donc", "car", "ni", "comme", "si", "tout",
    "tous", "toute", "toutes", "ont", "va", "vont", "etait", "sera", "ete", "etre", "avoir",
    "fait", "faire", "dit", "peut", "faut", "veut", "entre", "contre", "avant", "apres", "depuis",
    "chez", "sous", "vers", "encore", "aussi", "tres", "bien", "moins", "selon", "pourquoi",
    "comment", "quoi", "quand", "ans", "an", "aujourd", "hui", "video", "videos", "photo",
    "photos", "direct", "info", "infos", "nouveau", "nouvelle", "premier", "premiere",
})
# fmt: on
BRUIT = -1  # numéro BERTopic des articles qui n'entrent dans aucun thème


@dataclass(frozen=True)
class ArticleFenetre:
    id: str
    source: str
    titre: str
    texte: str  # titre + extrait (vecteurs.texte_article)


@dataclass(frozen=True)
class Theme:
    numero: int  # numéro BERTopic : 0 = le plus gros thème ; 1000 et plus : arbre des faits divers
    nom: str
    mots_cles: tuple[str, ...]
    taille: int
    # « sujet » (BERTopic) ; arbre des faits divers : « faits_divers » (la racine),
    # « departement », « commune », « lieu_inconnu »
    type: str = "sujet"
    parent: int | None = None  # numéro du thème parent (arbre des faits divers)
    departement: str | None = None  # code (« 31 »)
    code_insee: str | None = None


@dataclass(frozen=True)
class Affectation:
    article_id: str
    numero: int | None  # None = bruit
    probabilite: float


@dataclass
class Regroupement:
    themes: list[Theme]
    affectations: list[Affectation]
    modele: Any  # le BERTopic entraîné (sauvegardé comme artefact du run)


@dataclass(frozen=True)
class RunTermine:
    run_id: str
    jour: date
    fenetre_debut: datetime
    fenetre_fin: datetime
    hash_entree: str
    regroupement: Regroupement
    metriques: dict[str, float]
    version_modele: str  # version de gazette-themes-bertopic au registre MLflow
    # l'arbre Faits divers > département > commune, et le nœud de chaque fait divers
    themes_faits_divers: list[Theme] = field(default_factory=list)
    affectations_faits_divers: list[Affectation] = field(default_factory=list)


def hash_entree(articles: list[ArticleFenetre]) -> str:
    """L'empreinte des données d'entrée : deux runs de même hash ont vu les mêmes articles."""
    h = hashlib.sha256()
    for a in sorted(articles, key=lambda a: a.id):
        h.update(f"{a.id}\t{a.texte}\n".encode())
    return h.hexdigest()


def regrouper(
    articles: list[ArticleFenetre], vecteurs: dict[str, np.ndarray], config: ConfigRegroupement
) -> Regroupement:
    """Regroupe les articles. Même entrée (en tout ordre) + même config = même sortie."""
    # imports tardifs : ces bibliothèques mettent plusieurs secondes à charger
    from bertopic import BERTopic
    from hdbscan import HDBSCAN
    from sklearn.feature_extraction.text import CountVectorizer
    from umap import UMAP

    ordre = sorted(articles, key=lambda a: a.id)  # à entrée égale, ordre égal
    modele = BERTopic(
        embedding_model=None,  # les vecteurs sont fournis (et mis en cache) par vecteurs.py
        # « english » (le défaut) supprimerait tout caractère non ASCII avant le nommage :
        # « présidentielle » deviendrait « prsidentielle ». Les accents sont retirés plus loin.
        language="multilingual",
        # n_jobs=1 : de toute façon imposé par UMAP dès qu'il y a une graine
        umap_model=UMAP(**config.umap, n_jobs=1),
        hdbscan_model=HDBSCAN(**config.hdbscan, metric="euclidean", prediction_data=True),
        vectorizer_model=CountVectorizer(
            lowercase=True,
            strip_accents="unicode",
            stop_words=MOTS_VIDES_THEMES,
            ngram_range=(1, config.ngram_max),
        ),
        top_n_words=config.mots_cles,
        calculate_probabilities=False,
    )
    numeros, probas = modele.fit_transform(
        [a.texte for a in ordre], np.vstack([vecteurs[a.id] for a in ordre])
    )
    numeros = [int(n) for n in numeros]
    mots = {n: [mot for mot, _ in modele.get_topic(n)] for n in set(numeros) if n != BRUIT}
    themes, affectations = assembler(ordre, numeros, list(probas), mots, config)
    return Regroupement(themes=themes, affectations=affectations, modele=modele)


def assembler(
    ordre: list[ArticleFenetre],
    numeros: list[int],
    probas: list[float],
    mots: dict[int, list[str]],
    config: ConfigRegroupement,
) -> tuple[list[Theme], list[Affectation]]:
    """Traduit la sortie de BERTopic : thèmes nommés, une affectation par article (-1 = bruit)."""
    tailles: dict[int, int] = {}
    for n in numeros:
        tailles[n] = tailles.get(n, 0) + 1
    themes = []
    for n in sorted(tailles):
        if n == BRUIT:
            continue
        cles = tuple(mots[n][: config.mots_cles])
        nom = " · ".join(cles[: config.mots_dans_le_nom])
        themes.append(Theme(numero=n, nom=nom, mots_cles=cles, taille=tailles[n]))
    affectations = [
        Affectation(a.id, None if n == BRUIT else n, round(float(p), 4))
        for a, n, p in zip(ordre, numeros, probas, strict=True)
    ]
    return themes, affectations


def metriques(affectations: list[Affectation], vecteurs: dict[str, np.ndarray]) -> dict[str, float]:
    """Nombre de thèmes, taille médiane, part de bruit, silhouette (si au moins 2 thèmes).

    La silhouette (de -1 à 1 : plus c'est haut, mieux les thèmes sont séparés) est calculée sur
    les vecteurs d'origine, distance cosinus, sans le bruit : elle ne dépend pas des réglages UMAP.
    """
    classes = [a for a in affectations if a.numero is not None]
    tailles: dict[int, int] = {}
    for a in classes:
        tailles[a.numero] = tailles.get(a.numero, 0) + 1
    total = len(affectations)
    resultat: dict[str, float] = {
        "nb_articles": total,
        "nb_themes": len(tailles),
        "taille_mediane": statistics.median(tailles.values()) if tailles else 0,
        "part_bruit": round((total - len(classes)) / total, 4) if total else 0.0,
    }
    if len(tailles) >= 2:
        from sklearn.metrics import silhouette_score

        x = np.vstack([vecteurs[a.article_id] for a in classes])
        labels = [a.numero for a in classes]
        resultat["silhouette"] = round(float(silhouette_score(x, labels, metric="cosine")), 4)
    return resultat


def doit_regrouper(maintenant: datetime, jour_dernier_run: date | None, heure: int) -> bool:
    """Le run du jour : à partir de `heure` (Paris), s'il n'a pas encore eu lieu aujourd'hui."""
    return maintenant.astimezone(PARIS).hour >= heure and jour_dernier_run != jour_paris(maintenant)
