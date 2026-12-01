"""Le tri d'un passage, assemblé : fichiers bruts → règles → articles_propres / rejets.

Sans Prefect : le flow (flows.py) et la commande `gazette retrier` s'en servent tous les deux.
"""

import json
from datetime import datetime, timedelta
from pathlib import Path

import psycopg

from gazette.db import (
    articles_a_classer,
    enregistrer_decisions,
    enregistrer_faits_divers,
    gardes_recents,
    ids_tries,
    purger_rejets,
    remplacer_tri,
    textes_propres,
)
from gazette.faits_divers import FaitDivers, Geographie, charger_regles_fd, classer
from gazette.normalisation import ArticleNormalise, normaliser_article
from gazette.regles import ConfigQualite
from gazette.storage import ids_bruts, purger_bruts, purger_journal
from gazette.tri import Decision, trier

RETARD_REJETS = timedelta(hours=1)  # voir purger()


def lire_a_trier(data_dir: Path, deja_tries: set[str]) -> tuple[list[ArticleNormalise], list[str]]:
    """Les fichiers bruts pas encore triés, normalisés ; et un message par fichier illisible.

    Un fichier illisible n'est inséré nulle part : il sera retenté au passage suivant.
    """
    articles, erreurs = [], []
    for article_id, path in ids_bruts(data_dir).items():
        if article_id in deja_tries:
            continue
        chemin_brut = path.relative_to(data_dir).as_posix()
        try:
            brut = json.loads(path.read_text(encoding="utf-8"))
            articles.append(normaliser_article(brut, chemin_brut))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            erreurs.append(f"{chemin_brut} : illisible ({exc!r})")
    return articles, erreurs


def trier_lot(
    conn: psycopg.Connection, data_dir: Path, config: ConfigQualite, traite_le: datetime
) -> tuple[list[Decision], list[str]]:
    """Trie tout ce qui ne l'est pas encore et l'enregistre ; renvoie décisions et erreurs."""
    articles, erreurs = lire_a_trier(data_dir, ids_tries(conn))
    if not articles:
        return [], erreurs
    fenetre = max(r.params["fenetre_heures"] for r in config.regles if "fenetre_heures" in r.params)
    depuis = min(a.publie_le for a in articles) - timedelta(hours=fenetre)
    decisions = trier(articles, config, gardes_recents(conn, depuis))
    enregistrer_decisions(conn, decisions, traite_le)
    return decisions, erreurs


def vecteurs_perimes(decisions: list[Decision], existants: dict[str, tuple[str, str]]) -> list[str]:
    """Les articles qui restent propres mais dont le titre ou l'extrait nettoyé a changé (par
    exemple après une modification du nettoyage) : leur vecteur en cache ne correspond plus."""
    return [
        d.article.id
        for d in decisions
        if d.regle is None
        and d.article.id in existants
        and existants[d.article.id] != (d.article.titre, d.article.resume)
    ]


def retrier_tout(
    conn: psycopg.Connection, data_dir: Path, config: ConfigQualite, traite_le: datetime
) -> tuple[list[Decision], list[str]]:
    """Retrie tout le brut avec les règles actuelles (gazette retrier) ; décisions et erreurs."""
    articles, erreurs = lire_a_trier(data_dir, set())
    decisions = trier(articles, config, [])
    remplacer_tri(conn, decisions, traite_le, vecteurs_perimes(decisions, textes_propres(conn)))
    return decisions, erreurs


def reperer_faits_divers(
    conn: psycopg.Connection, regles_path: Path, traite_le: datetime | None
) -> tuple[list[FaitDivers], int]:
    """Classe les articles propres triés à `traite_le` (tous si None) : faits divers ou non.

    Renvoie les faits divers et le nombre d'articles examinés. Les règles et la liste des
    communes sont relues à chaque appel : un changement de faits_divers.yaml s'applique au
    passage suivant (et à tout le stock avec `gazette faits-divers --recalculer`).
    """
    regles = charger_regles_fd(regles_path)
    geo = Geographie.depuis_fichiers(regles_path.parent, regles.ignores)
    articles = articles_a_classer(conn, traite_le)
    faits = [f for a in articles if (f := classer(a, regles, geo)) is not None]
    enregistrer_faits_divers(conn, [a.id for a in articles], faits)
    return faits, len(articles)


def purger(
    conn: psycopg.Connection, data_dir: Path, maintenant: datetime, jours: int
) -> dict[str, int]:
    """Rétention : brut, puis rejets, puis journal, de plus de `jours` jours.

    L'ordre compte : si on effaçait le rejet avant le fichier, ce fichier serait vu comme
    « pas encore trié » et trié de nouveau. Le fichier est écrit quelques secondes après le
    `recupere_le` de son rejet (le début du passage) : les rejets sont donc purgés avec une heure
    de retard sur le brut, pour qu'un rejet ne parte jamais avant son fichier.
    """
    avant = maintenant - timedelta(days=jours)
    return {
        "bruts": purger_bruts(data_dir, avant),
        "rejets": purger_rejets(conn, avant - RETARD_REJETS),
        "journal": purger_journal(data_dir, avant.date()),
    }
