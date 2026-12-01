"""Décision finale pour un lot d'articles : règles, puis doublons (fonction pure).

Doublons : on garde le plus ancien. Chaque article est comparé aux articles déjà gardés (en base,
et plus tôt dans le même lot) publiés à moins de `fenetre_heures`. Un rejet pour doublon garde
`doublon_de` = l'id de l'article gardé : on peut toujours compter toutes les sources d'un sujet.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from gazette.normalisation import ArticleNormalise
from gazette.regles import ConfigQualite, premiere_regle


def jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    """Mots en commun ÷ mots distincts des deux titres ; 0 si l'un des deux est vide."""
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


@dataclass(frozen=True)
class Garde:
    """Un article déjà gardé, réduit à ce qu'il faut pour reconnaître un doublon."""

    id: str
    source: str
    publie_le: datetime
    mots: frozenset[str]


@dataclass(frozen=True)
class Decision:
    article: ArticleNormalise
    regle: str | None  # None = gardé
    detail: str | None = None
    doublon_de: str | None = None


def _params(config: ConfigQualite, regle_id: str):
    return next(r.params for r in config.regles if r.id == regle_id)


def _doublon(
    article: ArticleNormalise, gardes: list[Garde], config: ConfigQualite
) -> Decision | None:
    exact = _params(config, "R10_doublon_exact")
    approche = _params(config, "R11_doublon_approche")

    def proches(fenetre_heures: float) -> list[Garde]:
        fenetre = timedelta(hours=fenetre_heures)
        # un article n'est jamais le doublon de lui-même (cas de deux passages simultanés)
        return [
            g
            for g in gardes
            if g.id != article.id and abs(g.publie_le - article.publie_le) <= fenetre
        ]

    if article.mots:
        for g in proches(exact["fenetre_heures"]):
            if g.mots == article.mots:
                return Decision(article, "R10_doublon_exact", f"même titre que {g.source}", g.id)

    # Chaque candidat est jugé à SON seuil (même source ou non), puis on garde le plus ressemblant
    # parmi ceux qui le passent. Prendre d'abord le plus ressemblant, puis tester son seuil, ferait
    # qu'un article d'une autre source à 0.8 (sous 0.85) masque un doublon de la même source à 0.7.
    meilleur, score = None, 0.0
    # à égalité de score, le plus ancien l'emporte
    for g in sorted(proches(approche["fenetre_heures"]), key=lambda g: (g.publie_le, g.id)):
        j = jaccard(article.mots, g.mots)
        seuil = approche["meme_source" if g.source == article.source else "autres_sources"]
        if j >= seuil and j > score:
            meilleur, score = g, j
    if meilleur is not None:
        detail = f"Jaccard {score:.2f} avec {meilleur.source}"
        return Decision(article, "R11_doublon_approche", detail, meilleur.id)
    return None


def trier(
    articles: Sequence[ArticleNormalise],
    config: ConfigQualite,
    gardes_recents: Sequence[Garde],
) -> list[Decision]:
    """Une décision par article, dans l'ordre de publication."""
    gardes = list(gardes_recents)
    decisions = []
    for article in sorted(articles, key=lambda a: (a.publie_le, a.id)):
        rejet = premiere_regle(article, config.regles)
        if rejet:
            decisions.append(Decision(article, *rejet))
            continue
        doublon = _doublon(article, gardes, config)
        if doublon:
            decisions.append(doublon)
            continue
        decisions.append(Decision(article, None))
        gardes.append(Garde(article.id, article.source, article.publie_le, article.mots))
    return decisions
