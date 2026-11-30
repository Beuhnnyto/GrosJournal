"""Point d'entrée `gazette`."""

import argparse
import sys

import psycopg

from gazette.collect import SEUIL_SOMMEIL
from gazette.config import Settings
from gazette.db import format_date, migrer, reveiller, tableau_sources
from gazette.sources import Source
from gazette.storage import nettoyer_payloads

PLANNING = "*/30 * * * *"  # toutes les 30 min (consigne TD 3 : 30 à 60 min)


def _etat(settings: Settings) -> None:
    """Combien d'articles par source, et lesquelles ont dormi ?"""
    racine = settings.data_dir / "articles_bruts"
    with psycopg.connect(settings.database_url) as conn:
        lignes = tableau_sources(conn)
    print(f"{'source':<20} {'actif':<6} {'articles':>8}  {'dernière réussite':<17} échecs  erreur")
    for ligne in lignes:
        slug = Source(ligne["nom"], "", "", "").slug
        nb = len(list((racine / slug).glob("*.json"))) if (racine / slug).is_dir() else 0
        echecs = ligne["echecs_consecutifs"]
        dort = " (SOMMEIL)" if echecs >= SEUIL_SOMMEIL else ""
        print(
            f"{ligne['nom']:<20} {'oui' if ligne['actif'] else 'non':<6} {nb:>8}  "
            f"{format_date(ligne['derniere_reussite']):<17} {echecs:>6}{dort}  "
            f"{ligne['derniere_erreur'] or ''}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(prog="gazette")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("migrate", help="mettre la base à jour (migrations Alembic)")
    ingest = sub.add_parser("ingest", help="collecter toutes les sources maintenant")
    ingest.add_argument("--sources", help="chemin vers sources.csv")
    sub.add_parser("serve", help="collecter automatiquement toutes les 30 min")
    sub.add_parser("etat", help="articles par source, réussites, échecs, sources en sommeil")
    wake = sub.add_parser("reveiller", help="sortir une source du sommeil")
    wake.add_argument("nom", help='nom exact de la source, ex. "Le Monde"')
    sub.add_parser(
        "nettoyer-brut",
        help="appliquer les règles actuelles du payload (images, crédits…) aux fichiers existants",
    )
    args = parser.parse_args()
    settings = Settings.from_env()

    if args.command == "migrate":
        migrer(settings.database_url)
    elif args.command == "ingest":
        from gazette.flows import ingest_feeds  # import tardif : Prefect est long à charger

        migrer(settings.database_url)
        ingest_feeds(sources_path=args.sources)
    elif args.command == "serve":
        from prefect.schedules import Cron

        from gazette.flows import ingest_feeds

        migrer(settings.database_url)
        ingest_feeds.serve(
            name="toutes-les-30-min", schedules=[Cron(PLANNING, timezone="Europe/Paris")]
        )
    elif args.command == "etat":
        _etat(settings)
    elif args.command == "reveiller":
        with psycopg.connect(settings.database_url) as conn:
            if not reveiller(conn, args.nom):
                sys.exit(f"Source inconnue : {args.nom!r} (voir `gazette etat`)")
        print(f"{args.nom} : compteur d'échecs remis à 0, collectée au prochain passage")
    elif args.command == "nettoyer-brut":
        n = nettoyer_payloads(settings.data_dir)
        print(f"{n} fichier(s) réécrit(s) dans {settings.data_dir / 'articles_bruts'}")


if __name__ == "__main__":
    main()
