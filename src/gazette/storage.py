"""Stockage brut : un fichier JSON par article, dans data/articles_bruts/<source>/<id>.json."""

import json
import os
from pathlib import Path

from gazette.parse import filtrer_payload
from gazette.sources import Source


def chemin_article(data_dir: Path, source: Source, article_id: str) -> Path:
    return data_dir / "articles_bruts" / source.slug / f"{article_id}.json"


def _ecrire_atomique(path: Path, article: dict) -> None:
    # On écrit à côté puis on renomme. Un plantage au milieu laisse au pire un .tmp (écrasé au
    # prochain passage), jamais un .json tronqué qui bloquerait l'article pour toujours.
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(article, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def ecrire_article(data_dir: Path, source: Source, article: dict) -> bool:
    """Écrit l'article s'il n'existe pas encore ; renvoie True s'il a été écrit.

    Le nom du fichier est l'id, calculé sur (source, lien) : « déjà collecté ? » revient à
    « le fichier existe-t-il ? ». C'est ce qui garantit zéro doublon d'un passage à l'autre.
    """
    path = chemin_article(data_dir, source, article["id"])
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    _ecrire_atomique(path, article)
    return True


def nettoyer_payloads(data_dir: Path) -> int:
    """Applique les règles actuelles du payload aux fichiers déjà écrits.

    Un article n'est jamais réécrit par la collecte : quand on interdit un nouveau champ (images,
    crédits photo…), les anciens fichiers le gardent. Cette fonction les corrige, et seulement
    eux. Renvoie le nombre de fichiers réécrits ; la relancer ne change plus rien.
    """
    reecrits = 0
    for path in sorted((data_dir / "articles_bruts").glob("*/*.json")):
        article = json.loads(path.read_text(encoding="utf-8"))
        payload = filtrer_payload(article.get("payload", {}))
        if payload != article.get("payload", {}):
            _ecrire_atomique(path, {**article, "payload": payload})
            reecrits += 1
    return reecrits
