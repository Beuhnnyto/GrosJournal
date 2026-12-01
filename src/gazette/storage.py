"""Stockage brut : un fichier JSON par article, dans data/articles_bruts/<source>/<id>.json."""

import json
import os
from datetime import date, datetime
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


def ids_bruts(data_dir: Path) -> dict[str, Path]:
    """id → chemin de chaque fichier brut, sans les ouvrir (le nom du fichier est l'id)."""
    return {p.stem: p for p in sorted((data_dir / "articles_bruts").glob("*/*.json"))}


def purger_bruts(data_dir: Path, avant: datetime) -> int:
    """Supprime les fichiers bruts écrits avant `avant` ; renvoie leur nombre.

    On se fie à la date de modification du fichier : il est écrit une seule fois, à la collecte
    (`nettoyer-brut` peut la rajeunir, ce qui ne fait que retarder sa purge).
    """
    limite = avant.timestamp()
    supprimes = 0
    for path in ids_bruts(data_dir).values():
        if path.stat().st_mtime < limite:
            path.unlink()
            supprimes += 1
    return supprimes


def purger_journal(data_dir: Path, avant: date) -> int:
    """Supprime les journaux `collecte-AAAA-MM-JJ.jsonl` des jours antérieurs à `avant`."""
    supprimes = 0
    for path in (data_dir / "journal").glob("collecte-*.jsonl"):
        try:
            jour = date.fromisoformat(path.stem.removeprefix("collecte-"))
        except ValueError:
            continue  # un fichier qui n'est pas à nous : on n'y touche pas
        if jour < avant:
            path.unlink()
            supprimes += 1
    return supprimes
