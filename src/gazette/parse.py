"""Transforme un flux RSS/Atom en articles bruts (champs de la consigne du TD 3)."""

import hashlib
import html
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from html.parser import HTMLParser

import feedparser

from gazette.sources import Source

SUMMARY_MAX_CHARS = 300

# Retirés du payload (feuille de route : « pas le texte intégral, pas les images, pas les
# commentaires ») et tout nom de personne (RGPD : auteur, contributeurs, crédit photo).
CHAMPS_INTERDITS = frozenset(
    {
        # personnes
        "author",
        "authors",
        "author_detail",
        "contributors",
        "publisher",
        "publisher_detail",
        "credit",  # <media:credit> : le nom du photographe
        # texte intégral
        "content",
        # commentaires
        "comments",
        "slash_comments",
        "wfw_commentrss",
    }
)
# Tous les champs Media RSS (<media:content>, <media:thumbnail>, <media:credit>…) : des images
PREFIXES_INTERDITS = ("media_",)


@dataclass(frozen=True)
class Lecture:
    """Résultat de la lecture d'un flux."""

    articles: list[dict]
    recus: int  # nombre d'items présents dans le flux, gardés ou non


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def html_to_text(value: str) -> str:
    extractor = _TextExtractor()
    extractor.feed(value)
    extractor.close()
    return re.sub(r"\s+", " ", html.unescape("".join(extractor.parts))).strip()


def truncate(text: str, max_chars: int = SUMMARY_MAX_CHARS) -> str:
    if len(text) <= max_chars:
        return text
    cut = text[: max_chars - 1].rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:.") + "…"


def article_id(source: str, lien: str) -> str:
    """Identifiant stable tiré de la clé naturelle (source, lien)."""
    return hashlib.sha256(f"{source}\n{lien}".encode()).hexdigest()


def _publie_le(entry: feedparser.FeedParserDict) -> datetime | None:
    # feedparser convertit déjà les dates en UTC (struct_time), RSS (pubDate) comme Atom (updated)
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if parsed is None:
        return None
    return datetime(*parsed[:6], tzinfo=UTC)


def _rubrique(entry: feedparser.FeedParserDict) -> str | None:
    # <category> en RSS, <category term="…"> en Atom : feedparser range les deux dans `tags`
    for tag in entry.get("tags") or []:
        term = (tag.get("term") or "").strip()
        if term:
            return term
    return None


def _lien_autorise(lien: dict) -> bool:
    # <enclosure> = pièce jointe (image d'illustration, parfois audio ou vidéo) : on n'en veut pas
    return lien.get("rel") != "enclosure" and not str(lien.get("type", "")).startswith("image/")


def filtrer_payload(item: dict) -> dict:
    """Retire d'un item les champs interdits et les liens vers des images.

    Sert à la collecte, et à nettoyer les fichiers écrits avant qu'un champ soit interdit.
    """
    gardes = {
        k: v
        for k, v in item.items()
        if k not in CHAMPS_INTERDITS and not k.startswith(PREFIXES_INTERDITS)
    }
    if "links" in gardes:
        gardes["links"] = [lien for lien in gardes["links"] if _lien_autorise(lien)]
    return gardes


def _payload(entry: feedparser.FeedParserDict) -> dict:
    """L'item tel que lu par feedparser, filtré, réduit à du JSON pur."""
    # default=str : filet de sécurité pour un type que JSON ne connaîtrait pas
    return json.loads(json.dumps(filtrer_payload(entry), ensure_ascii=False, default=str))


def parse_feed(content: bytes, source: Source, recupere_le: datetime) -> Lecture:
    """Un dict par article gardé. On ne garde jamais l'auteur (RGPD) ni le corps."""
    feed = feedparser.parse(content)
    if feed.bozo and not feed.entries:
        raise ValueError(f"Flux illisible pour {source.name}: {feed.bozo_exception}")

    articles = []
    for entry in feed.entries:
        lien = (entry.get("link") or "").strip()
        titre = html_to_text(entry.get("title") or "")
        if not lien or not titre:
            continue
        publie_le = _publie_le(entry)
        articles.append(
            {
                "id": article_id(source.name, lien),
                "source": source.name,
                "lien": lien,
                "titre": titre,
                "resume": truncate(html_to_text(entry.get("summary") or "")),
                "publie_le": publie_le.isoformat() if publie_le else None,
                "recupere_le": recupere_le.isoformat(),
                "rubrique": _rubrique(entry),
                "payload": _payload(entry),
            }
        )
    return Lecture(articles=articles, recus=len(feed.entries))
