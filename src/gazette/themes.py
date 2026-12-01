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
from gazette.evaluation import Verdict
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
} | {
    # TD 6 : mots qui ne disent jamais le sujet, mais remontaient en tête des noms
    # (« novembre · deux · famille », « matin · toulouse · pres ») : mois, nombres en lettres,
    # mots du temps qui passe. Les nombres en chiffres sont écartés par TOKENS_SANS_CHIFFRES.
    "janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet", "aout", "septembre",
    "octobre", "novembre", "decembre",
    "deux", "trois", "quatre", "cinq", "six", "sept", "huit", "neuf", "dix", "onze", "douze",
    "quinze", "vingt", "trente", "cent", "cents", "mille", "million", "millions", "milliard",
    "milliards", "deuxieme", "troisieme", "dernier", "derniere", "derniers", "dernieres",
    "matin", "soir", "nuit", "hier", "demain", "jour", "jours", "semaine", "semaines", "mois",
    "annee", "annees", "heure", "heures", "minutes", "week", "end", "pres", "lors", "fois",
})
# fmt: on
# un mot = au moins deux lettres et aucun chiffre : « 1er », « 2027 », « 91 511 » ne nomment rien
TOKENS_SANS_CHIFFRES = r"(?u)\b[^\W\d_]{2,}\b"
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
    # « departement », « autres » (départements sous le minimum, lieux inconnus)
    type: str = "sujet"
    parent: int | None = None  # numéro du thème parent (arbre des faits divers)
    departement: str | None = None  # code (« 31 »)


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
    version: int | None = None  # version des paramètres (registre versions_modele, TD 6)
    verdict: Verdict | None = None  # posé par regrouper_depuis_base après l'évaluation (TD 6)
    # l'arbre Faits divers > département, et le nœud de chaque fait divers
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
    from sklearn.feature_extraction.text import CountVectorizer

    ordre = sorted(articles, key=lambda a: a.id)  # à entrée égale, ordre égal
    umap_model, hdbscan_model = composants(config, len(ordre))
    modele = BERTopic(
        embedding_model=None,  # les vecteurs sont fournis (et mis en cache) par vecteurs.py
        # « english » (le défaut) supprimerait tout caractère non ASCII avant le nommage :
        # « présidentielle » deviendrait « prsidentielle ». Les accents sont retirés plus loin.
        language="multilingual",
        umap_model=umap_model,
        hdbscan_model=hdbscan_model,
        vectorizer_model=CountVectorizer(
            lowercase=True,
            strip_accents="unicode",
            stop_words=MOTS_VIDES_THEMES,
            token_pattern=TOKENS_SANS_CHIFFRES,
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


def composants(config: ConfigRegroupement, nb_articles: int) -> tuple[Any, Any]:
    """UMAP et HDBSCAN réglés d'après la config : ceux que BERTopic utilise, et ceux que la CI
    applique seule aux vecteurs d'un instantané (gazette evaluer). Mêmes objets = mêmes groupes.
    `nb_articles` : la taille minimale d'un thème en dépend (min_cluster_fraction)."""
    from hdbscan import HDBSCAN
    from umap import UMAP

    return (
        # n_jobs=1 : de toute façon imposé par UMAP dès qu'il y a une graine
        UMAP(**config.umap, n_jobs=1),
        HDBSCAN(
            # la taille minimale suit le volume du jour (clustering.yaml : min_cluster_fraction)
            min_cluster_size=config.taille_min_theme(nb_articles),
            min_samples=config.hdbscan["min_samples"],
            metric="euclidean",
            prediction_data=True,
        ),
    )


def grouper(vecteurs: np.ndarray, config: ConfigRegroupement) -> list[int]:
    """Les groupes, sans les noms : UMAP puis HDBSCAN, comme BERTopic. -1 = bruit.

    Les numéros diffèrent de ceux de BERTopic (qui les trie par taille), pas les groupes.
    """
    umap_model, hdbscan_model = composants(config, len(vecteurs))
    reduits = umap_model.fit_transform(vecteurs)
    return [int(n) for n in hdbscan_model.fit(reduits).labels_]


def affectations_depuis(ids: list[str], etiquettes: list[int]) -> list[Affectation]:
    """Les affectations d'après des étiquettes brutes (-1 = bruit), pour les métriques."""
    return [
        Affectation(i, None if n == BRUIT else n, 1.0) for i, n in zip(ids, etiquettes, strict=True)
    ]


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
    """Nombre de thèmes, taille médiane, part de bruit, part du plus gros thème, silhouette.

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
        # un thème qui avale une grosse part des articles classés est un fourre-tout (TD 6)
        "part_plus_gros_theme": round(max(tailles.values()) / len(classes), 4) if tailles else 0.0,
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
