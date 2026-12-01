"""Traçage d'un run de regroupement dans MLflow (TD 5).

Un run dit tout ce qu'il faut pour le comprendre et le refaire :
- les données (fenêtre, nombre d'articles par source, hash de l'entrée) ;
- le modèle (nom, révision) et les versions des bibliothèques ;
- les paramètres (tout config/clustering.yaml, et son empreinte) ;
- les métriques (nombre de thèmes, taille médiane, part de bruit, silhouette…) ;
- les artefacts (thèmes nommés, affectations, la config telle quelle, le modèle BERTopic).
Ce module écrit dans un run déjà ouvert ; c'est regroupement.py qui l'ouvre et le ferme.
"""

import csv
import io
from collections import Counter
from datetime import datetime
from importlib.metadata import version
from pathlib import Path
from typing import Any

import mlflow

from gazette.clustering import ConfigRegroupement
from gazette.themes import ArticleFenetre, Regroupement

EXPERIENCE = "gazette-themes"
BIBLIOTHEQUES = ["bertopic", "sentence-transformers", "umap-learn", "hdbscan", "scikit-learn"]
PAQUET_PARAMETRES = 100  # MLflow limite le nombre de paramètres par appel


def versions() -> dict[str, str]:
    return {f"version.{b.replace('-', '_')}": version(b) for b in BIBLIOTHEQUES}


def parametres(
    config: ConfigRegroupement,
    articles: list[ArticleFenetre],
    debut: datetime,
    fin: datetime,
    hash_: str,
) -> dict[str, Any]:
    par_source = Counter(a.source for a in articles)
    return {
        "fenetre_debut": debut.isoformat(),
        "fenetre_fin": fin.isoformat(),
        "nb_articles": len(articles),
        "hash_entree": hash_,
        **{f"source.{s}": n for s, n in sorted(par_source.items())},
        "modele_nom": config.modele_nom,
        "modele_revision": config.modele_revision,
        "config_empreinte": config.empreinte,
        **config.aplatir(),
        **versions(),
    }


def themes_json(regroupement: Regroupement) -> dict[str, Any]:
    return {
        "themes": [
            {"numero": t.numero, "nom": t.nom, "mots_cles": list(t.mots_cles), "taille": t.taille}
            for t in regroupement.themes
        ]
    }


def affectations_csv(regroupement: Regroupement, articles: list[ArticleFenetre]) -> str:
    """Une ligne par article : à quel thème il a été rattaché (ou « bruit »)."""
    noms = {t.numero: t.nom for t in regroupement.themes}
    par_id = {a.id: a for a in articles}
    sortie = io.StringIO()
    ecrivain = csv.writer(sortie, lineterminator="\n")
    ecrivain.writerow(["article_id", "source", "titre", "theme"])
    for aff in regroupement.affectations:
        article = par_id[aff.article_id]
        theme = "bruit" if aff.numero is None else noms[aff.numero]
        ecrivain.writerow([article.id, article.source, article.titre, theme])
    return sortie.getvalue()


def journaliser(
    regroupement: Regroupement,
    articles: list[ArticleFenetre],
    config: ConfigRegroupement,
    config_path: Path,
    mesures: dict[str, float],
    debut: datetime,
    fin: datetime,
    hash_: str,
    dossier_modele: Path,
) -> None:
    """Écrit données, paramètres, métriques et artefacts dans le run MLflow actif."""
    tous = list(parametres(config, articles, debut, fin, hash_).items())
    for i in range(0, len(tous), PAQUET_PARAMETRES):
        mlflow.log_params(dict(tous[i : i + PAQUET_PARAMETRES]))
    mlflow.log_metrics(mesures)
    mlflow.log_dict(themes_json(regroupement), "themes.json")
    mlflow.log_text(affectations_csv(regroupement, articles), "affectations.csv")
    mlflow.log_artifact(str(config_path))
    mlflow.log_artifacts(str(dossier_modele), "modele")
