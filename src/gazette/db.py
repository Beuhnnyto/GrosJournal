"""SQL du projet : migrations (Alembic), table `sources`, et tables du tri (TD 4).

Les contrôles et le rapport gardent leurs requêtes de lecture près d'eux (controles.py,
rapport.py).
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

import psycopg
from alembic import command
from alembic.config import Config
from psycopg.rows import dict_row

from gazette.collect import EtatSource
from gazette.normalisation import mots_titre
from gazette.sources import Source
from gazette.tri import Decision, Garde


def url_sqlalchemy(database_url: str) -> str:
    """psycopg lit postgresql://… ; SQLAlchemy veut en plus le nom du pilote."""
    if database_url.startswith("postgresql://"):
        return "postgresql+psycopg://" + database_url.removeprefix("postgresql://")
    return database_url


def config_alembic(database_url: str, **kwargs: Any) -> Config:
    """Config Alembic sans alembic.ini : les migrations sont rangées dans le paquet."""
    cfg = Config(**kwargs)
    cfg.set_main_option("script_location", "gazette:migrations")
    # set_main_option passe par configparser : il faut doubler les % (mots de passe encodés)
    cfg.set_main_option("sqlalchemy.url", url_sqlalchemy(database_url).replace("%", "%%"))
    return cfg


def migrer(database_url: str) -> None:
    """Amène la base à la dernière version (alembic upgrade head). Sans effet si déjà à jour."""
    command.upgrade(config_alembic(database_url), "head")


SYNC = """
INSERT INTO sources (nom, type, url_flux, actif)
VALUES (%(nom)s, %(type)s, %(url_flux)s, %(actif)s)
ON CONFLICT (nom) DO UPDATE SET
    type = EXCLUDED.type,
    actif = EXCLUDED.actif,
    url_flux = EXCLUDED.url_flux,
    -- nouvelle URL = nouveau départ : on oublie le compteur et les validateurs de l'ancienne
    echecs_consecutifs = CASE WHEN sources.url_flux = EXCLUDED.url_flux
                              THEN sources.echecs_consecutifs ELSE 0 END,
    etag = CASE WHEN sources.url_flux = EXCLUDED.url_flux THEN sources.etag END,
    last_modified = CASE WHEN sources.url_flux = EXCLUDED.url_flux
                         THEN sources.last_modified END,
    derniere_erreur = CASE WHEN sources.url_flux = EXCLUDED.url_flux
                           THEN sources.derniere_erreur END
"""


def synchroniser_sources(conn: psycopg.Connection, sources: list[Source]) -> None:
    """Recopie sources.csv (toutes les lignes, actives ou non) dans la table `sources`.

    L'état de collecte (réussite, échecs, ETag…) n'est pas touché, sauf si l'URL a changé.
    Une source retirée du CSV reste dans la table, avec actif = false.
    """
    with conn.cursor() as cur:
        for s in sources:
            cur.execute(SYNC, {"nom": s.name, "type": s.type, "url_flux": s.url, "actif": s.actif})
        cur.execute(
            "UPDATE sources SET actif = false WHERE NOT (nom = ANY(%s))",
            ([s.name for s in sources],),
        )
    conn.commit()


def lire_etats(conn: psycopg.Connection, sources: list[Source]) -> list[EtatSource]:
    """L'état de collecte de chaque source demandée (dans le même ordre)."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            "SELECT nom, derniere_reussite, echecs_consecutifs, etag, last_modified,"
            " derniere_erreur FROM sources WHERE nom = ANY(%s)",
            ([s.name for s in sources],),
        )
        lignes = {ligne.pop("nom"): ligne for ligne in cur.fetchall()}
    return [EtatSource(source=s, **lignes.get(s.name, {})) for s in sources]


def enregistrer_etat(conn: psycopg.Connection, etat: EtatSource) -> None:
    conn.execute(
        """
        UPDATE sources SET
            derniere_reussite = %(derniere_reussite)s,
            echecs_consecutifs = %(echecs_consecutifs)s,
            etag = %(etag)s,
            last_modified = %(last_modified)s,
            derniere_erreur = %(derniere_erreur)s
        WHERE nom = %(nom)s
        """,
        {
            "nom": etat.source.name,
            "derniere_reussite": etat.derniere_reussite,
            "echecs_consecutifs": etat.echecs_consecutifs,
            "etag": etat.etag,
            "last_modified": etat.last_modified,
            "derniere_erreur": etat.derniere_erreur,
        },
    )
    conn.commit()


def reveiller(conn: psycopg.Connection, nom: str) -> bool:
    """Remet le compteur d'échecs à zéro ; renvoie False si la source est inconnue."""
    cur = conn.execute("UPDATE sources SET echecs_consecutifs = 0 WHERE nom = %s", (nom,))
    conn.commit()
    return cur.rowcount == 1


def tableau_sources(conn: psycopg.Connection) -> list[dict[str, Any]]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT * FROM sources ORDER BY actif DESC, nom")
        return cur.fetchall()


def format_date(valeur: datetime | None) -> str:
    return valeur.astimezone().strftime("%d/%m %H:%M") if valeur else "jamais"


# --- TD 4 : articles_propres et rejets -------------------------------------------------------


def ids_tries(conn: psycopg.Connection) -> set[str]:
    """Les ids déjà triés, gardés ou rejetés : les autres fichiers bruts restent à trier."""
    cur = conn.execute("SELECT id FROM articles_propres UNION ALL SELECT id FROM rejets")
    return {ligne[0] for ligne in cur.fetchall()}


def gardes_recents(conn: psycopg.Connection, depuis: datetime) -> list[Garde]:
    """Les articles propres publiés depuis `depuis`, pour reconnaître les doublons."""
    cur = conn.execute(
        "SELECT id, source, publie_le, titre FROM articles_propres WHERE publie_le >= %s",
        (depuis,),
    )
    return [Garde(i, s, p, mots_titre(t)) for i, s, p, t in cur.fetchall()]


PROPRE = """
INSERT INTO articles_propres (id, source, lien, titre, extrait, publie_le, date_estimee, rubrique,
                              chemin_brut, recupere_le, traite_le)
VALUES (%(id)s, %(source)s, %(lien)s, %(titre)s, %(resume)s, %(publie_le)s, %(date_estimee)s,
        %(rubrique)s, %(chemin_brut)s, %(recupere_le)s, %(traite_le)s)
ON CONFLICT (id) DO NOTHING
"""
REJET = """
INSERT INTO rejets (id, source, lien, titre, publie_le, regle, detail, doublon_de, chemin_brut,
                    recupere_le, traite_le)
VALUES (%(id)s, %(source)s, %(lien)s, %(titre)s, %(publie_le)s, %(regle)s, %(detail)s,
        %(doublon_de)s, %(chemin_brut)s, %(recupere_le)s, %(traite_le)s)
ON CONFLICT (id) DO NOTHING
"""


def enregistrer_decisions(
    conn: psycopg.Connection, decisions: Sequence[Decision], traite_le: datetime
) -> None:
    """Range chaque article dans articles_propres ou dans rejets (un seul commit)."""
    with conn.cursor() as cur:
        for d in decisions:
            a = d.article
            valeurs = {
                "id": a.id,
                "source": a.source,
                "lien": a.lien,
                "titre": a.titre,
                "resume": a.resume,
                "publie_le": a.publie_le,
                "date_estimee": a.date_estimee,
                "rubrique": a.rubrique,
                "chemin_brut": a.chemin_brut,
                "recupere_le": a.recupere_le,
                "traite_le": traite_le,
                "regle": d.regle,
                "detail": d.detail,
                "doublon_de": d.doublon_de,
            }
            cur.execute(PROPRE if d.regle is None else REJET, valeurs)
    conn.commit()


def vider_tri(conn: psycopg.Connection) -> None:
    """Oublie tout le tri (avant `gazette retrier`) ; les fichiers bruts ne sont pas touchés."""
    conn.execute("TRUNCATE articles_propres, rejets")
    conn.commit()


def purger_rejets(conn: psycopg.Connection, avant: datetime) -> int:
    cur = conn.execute("DELETE FROM rejets WHERE recupere_le < %s", (avant,))
    conn.commit()
    return cur.rowcount


def chercher_article(conn: psycopg.Connection, article_id: str) -> dict[str, Any] | None:
    """La ligne d'un article, gardé ou rejeté, avec la table où il est (clé « table »)."""
    with conn.cursor(row_factory=dict_row) as cur:
        for table in ("articles_propres", "rejets"):
            cur.execute(f"SELECT * FROM {table} WHERE id = %s", (article_id,))
            ligne = cur.fetchone()
            if ligne:
                return {"table": table, **ligne}
    return None
