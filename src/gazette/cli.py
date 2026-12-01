"""Point d'entrée `gazette`."""

import argparse
import json
import sys
from datetime import UTC, date, datetime

import httpx
import psycopg

from gazette.alerte import envoyer_discord, raison_echec
from gazette.clustering import charger_config
from gazette.collect import SEUIL_SOMMEIL
from gazette.config import Settings
from gazette.db import (
    chercher_article,
    format_date,
    migrer,
    reveiller,
    tableau_sources,
    themes_du_jour,
    vider_tri,
)
from gazette.qualite import trier_lot
from gazette.regles import charger_regles
from gazette.sources import Source
from gazette.storage import nettoyer_payloads

PLANNING = "*/30 * * * *"  # toutes les 30 min (consigne TD 3 : 30 à 60 min)
MESSAGE_TEST = "✅ Test d'alerte de la gazette : le webhook fonctionne."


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


def _retrier(settings: Settings) -> None:
    """Après un changement de regles.toml : les articles déjà triés suivent les nouvelles règles."""
    config = charger_regles(settings.regles_path)
    migrer(settings.database_url)
    with psycopg.connect(settings.database_url) as conn:
        vider_tri(conn)
        decisions, erreurs = trier_lot(conn, settings.data_dir, config, datetime.now(UTC))
    gardes = sum(d.regle is None for d in decisions)
    print(f"{gardes} gardés, {len(decisions) - gardes} rejetés")
    for erreur in erreurs:
        print(erreur, file=sys.stderr)


def _tracer(settings: Settings, article_id: str) -> None:
    """Remonte d'un article (propre ou rejeté) à son fichier brut, donc à l'item reçu."""
    with psycopg.connect(settings.database_url) as conn:
        ligne = chercher_article(conn, article_id)
    if ligne is None:
        sys.exit(f"Article inconnu : {article_id} (ni dans articles_propres, ni dans rejets)")
    for cle, valeur in ligne.items():
        print(f"{cle:<13} {valeur}")
    brut = settings.data_dir / ligne["chemin_brut"]
    if not brut.exists():
        sys.exit(f"\nFichier brut purgé ou absent : {brut} (rétention : 90 jours)")
    print(f"\n--- {brut}")
    print(json.dumps(json.loads(brut.read_text(encoding="utf-8")), ensure_ascii=False, indent=2))


def _regrouper(settings: Settings) -> None:
    """Un run tout de suite, sans condition d'heure : pour tester ou rattraper un jour manqué."""
    from gazette.regroupement import lien_run, regrouper_depuis_base  # long à charger

    config = charger_config(settings.clustering_path)
    migrer(settings.database_url)
    try:
        run, nb = regrouper_depuis_base(settings, config, datetime.now(UTC), "manuel")
    except RuntimeError as exc:
        sys.exit(str(exc))
    if run is None:
        sys.exit(f"pas assez d'articles : {nb} (minimum {config.min_articles})")
    m = run.metriques
    print(
        f"{int(m['nb_themes'])} thèmes sur {int(m['nb_articles'])} articles, "
        f"{m['part_bruit']:.0%} de bruit, {int(m['vecteurs_calcules'])} vecteur(s) calculé(s), "
        f"{m['duree_s']} s"
    )
    print(f"run {run.run_id} : {lien_run(settings.mlflow_tracking_uri, run.run_id)}")
    _afficher_themes(settings, run.jour)


def _afficher_themes(settings: Settings, jour: date | None) -> None:
    """Les thèmes du jour (le dernier run de ce jour) et le run qui les a produits."""
    with psycopg.connect(settings.database_url) as conn:
        resultat = themes_du_jour(conn, jour)
    if resultat is None:
        sys.exit("aucun regroupement en base" + (f" pour le {jour:%d/%m/%Y}" if jour else ""))
    run, themes = resultat
    print(
        f"run {run['run_id']} — {run['jour']:%d/%m/%Y} — {run['nb_articles']} articles, "
        f"{run['part_bruit']:.0%} de bruit"
    )
    for t in themes:
        print(f"{t['taille']:>4}  {t['nom']:<40} {', '.join(t['mots_cles'][:5])}")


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
    sub.add_parser(
        "retrier", help="oublier le tri et retrier tout le brut (après un changement de règle)"
    )
    tracer = sub.add_parser("tracer", help="d'où vient un article : sa décision et son brut")
    tracer.add_argument("id", help="id de l'article (64 caractères hexadécimaux)")
    sub.add_parser("alerte-test", help="envoyer un message de test sur le webhook Discord")
    sub.add_parser(
        "regrouper", help="regrouper les articles des dernières 24 h en thèmes, maintenant"
    )
    themes = sub.add_parser("themes", help="les thèmes du jour et le run qui les a produits")
    themes.add_argument("jour", nargs="?", type=date.fromisoformat, help="AAAA-MM-JJ")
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
        # limit=1 : un seul passage à la fois. Au redémarrage, Prefect rattrape les passages
        # manqués ; lancés ensemble, ils triaient les mêmes articles en parallèle (vu le 01/12).
        ingest_feeds.serve(
            name="toutes-les-30-min",
            schedules=[Cron(PLANNING, timezone="Europe/Paris")],
            limit=1,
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
    elif args.command == "retrier":
        _retrier(settings)
    elif args.command == "tracer":
        _tracer(settings, args.id)
    elif args.command == "alerte-test":
        if not settings.discord_webhook_url:
            sys.exit("DISCORD_WEBHOOK_URL absent : voir .env.example")
        try:
            envoyer_discord(settings.discord_webhook_url, MESSAGE_TEST)
        except httpx.HTTPError as exc:
            sys.exit(f"alerte non envoyée : {raison_echec(exc)}")
        print("message de test envoyé sur Discord")
    elif args.command == "regrouper":
        _regrouper(settings)
    elif args.command == "themes":
        _afficher_themes(settings, args.jour)


if __name__ == "__main__":
    main()
