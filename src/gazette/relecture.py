"""Relecture humaine d'un échantillon d'articles du run du jour (TD 6, gazette relire).

On ne connaît pas les « bons » thèmes d'avance : un humain regarde quelques articles et dit
s'ils sont bien placés. Le résultat est enregistré (table relectures, métrique MLflow) et, s'il
est trop bas, le run passe en « revue ».
"""

from collections.abc import Callable
from typing import Any

REPONSES = {"o", "n", "?"}


def bilan(reponses: list[str]) -> tuple[int, int]:
    """(bien placés, réponses o/n) : « ? » (je ne sais pas) ne compte ni pour ni contre."""
    tranchees = [r for r in reponses if r in ("o", "n")]
    return tranchees.count("o"), len(tranchees)


def insuffisante(bien: int, tranchees: int, bien_places_min: int, taille: int) -> bool:
    """Moins de bien_places_min/taille bien placés parmi les réponses o/n (6/10 par défaut)."""
    return tranchees > 0 and bien * taille < bien_places_min * tranchees


def poser_questions(
    echantillon: list[dict[str, Any]],
    demander: Callable[[str], str],
    afficher: Callable[[str], None],
) -> list[tuple[str, int | None, str]]:
    """Une question par article ; redemande tant que la réponse n'est pas o, n ou ?."""
    lignes = []
    for i, article in enumerate(echantillon, start=1):
        theme = f"thème « {article['nom']} »" if article["nom"] else "bruit (aucun thème)"
        afficher(f"\n{i}/{len(echantillon)} [{article['source']}] {article['titre']}\n  → {theme}")
        reponse = ""
        while reponse not in REPONSES:
            reponse = demander("  bien placé ? (o / n / ? = je ne sais pas) ").strip().lower()
        lignes.append((article["article_id"], article["theme_id"], reponse))
    return lignes
