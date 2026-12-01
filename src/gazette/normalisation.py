"""Nettoyage des champs d'un article : des fonctions pures, sans effet de bord.

Toutes sont idempotentes (les appliquer deux fois ne change rien de plus). On peut donc les repasser
sur le brut, même sur des fichiers déjà en partie nettoyés à la collecte.
"""

import html
import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from html.parser import HTMLParser
from urllib.parse import urlsplit

EXTRAIT_MAX = 300

# BOM, espaces de largeur nulle, « word joiner », trait d'union conditionnel : invisibles à l'écran,
# mais ils cassent les comparaisons de titres
INVISIBLES = re.compile("[﻿​‌‍⁠­]")
# traces typiques d'UTF-8 relu comme du Windows-1252 (« é » → « Ã© », « ’ » → « â€™ »)
TRACES_ENCODAGE = ("Ã", "â€")

# Mots qui ne disent rien du sujet, retirés avant de comparer deux titres (sans accents). Aucun
# nombre : « six mois » doit rester comparable.
# fmt: off
MOTS_VIDES = frozenset([
    "le", "la", "les", "l", "un", "une", "des", "du", "de", "d", "au", "aux", "a", "et", "ou",
    "en", "dans", "sur", "pour", "par", "avec", "sans", "ce", "cet", "cette", "ces", "son", "sa",
    "ses", "leur", "leurs", "qui", "que", "qu", "est", "sont", "ne", "pas", "plus", "se", "s",
    "y", "il", "elle", "ils", "elles", "on",
    "lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche",
])
# fmt: on


class _Texte(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.morceaux: list[str] = []

    def handle_data(self, data: str) -> None:
        self.morceaux.append(data)


def retirer_html(s: str) -> str:
    """Retire les balises et décode les entités (`&amp;` → `&`)."""
    lecteur = _Texte()
    lecteur.feed(s)
    lecteur.close()
    return html.unescape("".join(lecteur.morceaux))


def retirer_invisibles(s: str) -> str:
    return INVISIBLES.sub("", s)


def reparer_encodage(s: str) -> str:
    """Répare « DÃ©cision » en « Décision » ; renvoie `s` intact si ce n'est pas réparable."""
    if not any(trace in s for trace in TRACES_ENCODAGE):
        return s
    try:
        return s.encode("cp1252").decode("utf-8")
    except UnicodeError:
        return s


def normaliser_espaces(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def nettoyer_texte(s: str) -> str:
    return normaliser_espaces(reparer_encodage(retirer_invisibles(retirer_html(s))))


def borner_extrait(s: str, n: int = EXTRAIT_MAX) -> str:
    """Coupe au dernier mot entier avant `n` caractères, et ajoute `…`."""
    if len(s) <= n:
        return s
    coupe = s[: n - 1].rsplit(" ", 1)[0]
    return coupe.rstrip(" ,;:.") + "…"


def date_utc(iso: str | None, repli: str) -> tuple[datetime, bool]:
    """La date en UTC, et vrai si elle est estimée (le flux n'en donnait pas : date de collecte)."""
    if iso:
        return datetime.fromisoformat(iso).astimezone(UTC), False
    return datetime.fromisoformat(repli).astimezone(UTC), True


def hote_et_chemin(lien: str) -> tuple[str, str]:
    """(hôte, chemin) sans les paramètres ni l'ancre : ce que regardent les règles.

    Les paramètres sont exclus exprès : `utm_source=fluxpublicactu` (dans tous les liens
    Ouest-France) ferait passer chaque article pour une « publi ».
    """
    morceaux = urlsplit(lien)
    return (morceaux.hostname or "", morceaux.path)


def mots_titre(titre: str) -> frozenset[str]:
    """Les mots d'un titre, pour comparer deux titres : minuscules, sans accents ni mots vides."""
    sans_accents = "".join(
        c for c in unicodedata.normalize("NFKD", titre.lower()) if not unicodedata.combining(c)
    )
    return frozenset(
        mot
        for mot in re.findall(r"[a-z0-9]+", sans_accents)
        if len(mot) > 1 and mot not in MOTS_VIDES
    )


@dataclass(frozen=True)
class ArticleNormalise:
    id: str
    source: str
    lien: str
    titre: str
    resume: str
    publie_le: datetime
    date_estimee: bool
    recupere_le: datetime
    rubrique: str | None
    hote: str
    chemin: str
    mots: frozenset[str]
    chemin_brut: str  # relatif au dossier data/ : articles_bruts/<slug>/<id>.json


def normaliser_article(brut: dict, chemin_brut: str) -> ArticleNormalise:
    """Un fichier brut (dict) → un article prêt à passer devant les règles."""
    titre = nettoyer_texte(brut.get("titre") or "")
    recupere_le, _ = date_utc(brut["recupere_le"], brut["recupere_le"])
    publie_le, date_estimee = date_utc(brut.get("publie_le"), brut["recupere_le"])
    hote, chemin = hote_et_chemin(brut["lien"])
    return ArticleNormalise(
        id=brut["id"],
        source=brut["source"],
        lien=brut["lien"],
        titre=titre,
        resume=borner_extrait(nettoyer_texte(brut.get("resume") or "")),
        publie_le=publie_le,
        date_estimee=date_estimee,
        recupere_le=recupere_le,
        rubrique=nettoyer_texte(brut.get("rubrique") or "") or None,
        hote=hote,
        chemin=chemin,
        mots=mots_titre(titre),
        chemin_brut=chemin_brut,
    )
