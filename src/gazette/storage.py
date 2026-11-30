"""Stockage brut : un fichier JSON par article, dans data/articles_bruts/<source>/<id>.json."""

import json
import os
from pathlib import Path

from gazette.sources import Source


def chemin_article(data_dir: Path, source: Source, article_id: str) -> Path:
    return data_dir / "articles_bruts" / source.slug / f"{article_id}.json"


def ecrire_article(data_dir: Path, source: Source, article: dict) -> bool:
    """Écrit l'article s'il n'existe pas encore ; renvoie True s'il a été écrit.

    Le nom du fichier est l'id, calculé sur (source, lien) : « déjà collecté ? » revient à
    « le fichier existe-t-il ? ». C'est ce qui garantit zéro doublon d'un passage à l'autre.
    """
    path = chemin_article(data_dir, source, article["id"])
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    # Écriture atomique : on écrit à côté puis on renomme. Un plantage au milieu laisse au pire
    # un .tmp (écrasé au prochain passage), jamais un .json tronqué qui bloquerait l'article.
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(article, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    return True
