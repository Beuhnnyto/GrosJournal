"""Tout le SQL du projet : migrations (Alembic) et table `sources`."""

from datetime import datetime
from typing import Any

import psycopg
from alembic import command
from alembic.config import Config
from psycopg.rows import dict_row

from gazette.collect import EtatSource
from gazette.sources import Source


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
