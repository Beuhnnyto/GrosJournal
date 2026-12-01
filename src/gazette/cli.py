"""Point d'entrée `gazette`."""

import argparse
import json
import os
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import numpy as np
import psycopg

from gazette.alerte import envoyer_discord, raison_echec
from gazette.collect import SEUIL_SOMMEIL
from gazette.config import Settings
from gazette.db import (
    chercher_article,
    echantillon_relecture,
    enregistrer_relectures,
    evaluation_existe,
    faits_divers_recents,
    format_date,
    historique_recent,
    lister_versions,
    marquer_revue,
    migrer,
    reveiller,
    tableau_sources,
    themes_du_jour,
)
from gazette.faits_divers import Geographie, charger_regles_fd, dessiner_arbre
from gazette.qualite import reperer_faits_divers, retrier_tout
from gazette.rapport import jour_paris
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
        decisions, erreurs = retrier_tout(conn, settings.data_dir, config, datetime.now(UTC))
        faits, _ = reperer_faits_divers(conn, settings.faits_divers_path, None)
    gardes = sum(d.regle is None for d in decisions)
    print(f"{gardes} gardés, {len(decisions) - gardes} rejetés, dont {len(faits)} faits divers")
    for erreur in erreurs:
        print(erreur, file=sys.stderr)


def _faits_divers(settings: Settings, args: argparse.Namespace) -> None:
    """Les faits divers des dernières 24 h, d'une commune ou d'un département (la requête du
    frontend) ; --recalculer reclasse tout le stock après un changement de faits_divers.yaml."""
    migrer(settings.database_url)
    with psycopg.connect(settings.database_url) as conn:
        if args.recalculer:
            faits, examines = reperer_faits_divers(conn, settings.faits_divers_path, None)
            print(f"{len(faits)} faits divers sur {examines} articles propres")
        code_insee = None
        if args.commune:
            regles = charger_regles_fd(settings.faits_divers_path)
            geo = Geographie.depuis_fichiers(settings.faits_divers_path.parent, regles.ignores)
            communes = geo.par_nom.get(args.commune, [])
            if not communes:
                sys.exit(f"commune inconnue : {args.commune!r} (nom exact, avec accents)")
            code_insee = max(communes, key=lambda c: c.population).code_insee
        fin = datetime.now(UTC)
        lignes = faits_divers_recents(
            conn, fin - timedelta(hours=args.heures), fin, code_insee, args.departement
        )
    for f in lignes:
        lieu = f["commune"] or (f"dép. {f['departement']}" if f["departement"] else "lieu inconnu")
        if f["commune"]:
            lieu += f" ({f['departement']})"
        print(f"{format_date(f['publie_le'])}  {lieu:<28} {f['source']:<20} {f['titre'][:90]}")
    print(f"{len(lignes)} fait(s) divers sur {args.heures} h")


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
    """Un run tout de suite, sans condition d'heure, via le flow Prefect regrouper-themes."""
    from gazette.flows import regrouper_themes  # long à charger

    migrer(settings.database_url)
    run_id = regrouper_themes(declencheur="manuel")
    if run_id is None:
        sys.exit("pas de run (voir le journal ci-dessus)")
    _afficher_themes(settings, None)


def _afficher_themes(settings: Settings, jour: date | None) -> None:
    """Les thèmes du jour (le dernier run de ce jour) et le run qui les a produits."""
    with psycopg.connect(settings.database_url) as conn:
        resultat = themes_du_jour(conn, jour)
    if resultat is None:
        sys.exit("aucun regroupement en base" + (f" pour le {jour:%d/%m/%Y}" if jour else ""))
    run, themes = resultat
    print(
        f"run {run['run_id']} — {run['jour']:%d/%m/%Y} — {run['nb_articles']} articles, "
        f"{run['part_bruit']:.0%} de bruit — modèle gazette-themes-bertopic "
        f"v{run['version_modele']}"
    )
    for t in themes:
        if t["type"] == "sujet":
            print(f"{t['taille']:>4}  {t['nom']:<40} {', '.join(t['mots_cles'][:5])}")
    arbre = [
        (t["numero"], t["parent"], t["nom"], t["taille"]) for t in themes if t["type"] != "sujet"
    ]
    if arbre:
        print()
        print("\n".join(dessiner_arbre(arbre)))


def _par_defaut() -> str:
    return os.environ.get("USER") or os.environ.get("USERNAME") or "inconnu"


def _copier_alias(settings: Settings, conn: psycopg.Connection) -> None:
    """Recopie l'alias production dans MLflow ; un échec n'annule rien (la table fait foi)."""
    if not settings.mlflow_tracking_uri:
        print("MLflow non configuré : alias production non recopié (la table fait foi)")
        return
    import mlflow

    from gazette.registre import copier_dans_mlflow

    mlflow.set_tracking_uri(settings.mlflow_tracking_uri)
    try:
        numero = copier_dans_mlflow(conn, mlflow.MlflowClient())
    except Exception as exc:
        print(f"attention : alias production non recopié dans MLflow ({exc})")
        return
    if numero is None:
        print("MLflow : pas encore de run accepté pour cette version (alias posé au prochain)")
    else:
        print(f"MLflow : alias production → gazette-themes-bertopic v{numero}")


def _changer_version(settings: Settings, version: int | None, par: str, raison: str | None) -> None:
    """version=None : retour arrière ; sinon promotion de cette version."""
    from gazette.registre import RegistreErreur, promouvoir, retour_arriere

    with psycopg.connect(settings.database_url) as conn:
        try:
            if version is None:
                v = retour_arriere(conn, par, raison)
            else:
                v = promouvoir(conn, version, par, raison)
        except RegistreErreur as exc:
            sys.exit(str(exc))
        conn.commit()
        print(f"version {v.version} en service ({v.origine}, empreinte {v.empreinte[:12]})")
        print("elle sera utilisée au prochain run (gazette regrouper pour relancer maintenant)")
        _copier_alias(settings, conn)


def _versions(settings: Settings) -> None:
    with psycopg.connect(settings.database_url) as conn:
        versions = lister_versions(conn)
        historique = historique_recent(conn)
    if not versions:
        sys.exit("registre vide : la première version est enregistrée au premier regroupement")
    print(f"{'n°':>3}  {'statut':<10} {'promue le':<17} {'par':<14} {'origine':<16} empreinte")
    for v in versions:
        print(
            f"{v.version:>3}  {v.statut:<10} {format_date(v.promue_le):<17} "
            f"{v.par_qui or '-':<14} {v.origine:<16} {v.empreinte[:12]}"
        )
    print("\nhistorique (le plus récent d'abord) :")
    for h in historique:
        raison = f" — {h['raison']}" if h["raison"] else ""
        print(
            f"  {format_date(h['le'])}  v{h['version']} {h['de_statut'] or '-'} → {h['a_statut']}"
            f" ({h['action']}, {h['par_qui']}){raison}"
        )


def _relire(settings: Settings, jour: date | None, par: str) -> None:
    """Relecture humaine de l'échantillon du run du jour (interactif)."""
    from gazette.evaluation import charger_evaluation
    from gazette.relecture import bilan, insuffisante, poser_questions

    config = charger_evaluation(settings.evaluation_path)
    with psycopg.connect(settings.database_url) as conn:
        resultat = themes_du_jour(conn, jour)
        if resultat is None:
            sys.exit("aucun regroupement en base" + (f" pour le {jour:%d/%m/%Y}" if jour else ""))
        run_id = resultat[0]["run_id"]
        if not evaluation_existe(conn, run_id):
            sys.exit(f"le run {run_id} date d'avant le TD 6 (pas de verdict) : gazette regrouper")
        echantillon = echantillon_relecture(conn, run_id, config.taille_echantillon)
        print(f"run {run_id} du {resultat[0]['jour']:%d/%m/%Y} : {len(echantillon)} articles")
        lignes = poser_questions(echantillon, input, print)
        enregistrer_relectures(conn, run_id, lignes, par)
        bien, tranchees = bilan([r for _, _, r in lignes])
        resume = f"relecture : {bien}/{tranchees} bien placés"
        revue = insuffisante(bien, tranchees, config.bien_places_min, config.taille_echantillon)
        if revue:
            marquer_revue(conn, run_id, resume)
        conn.commit()
    print(f"\n{resume}" + (" → run passé en « revue »" if revue else ""))
    if settings.mlflow_tracking_uri:
        import mlflow

        mlflow.set_tracking_uri(settings.mlflow_tracking_uri)
        client = mlflow.MlflowClient()
        try:
            client.log_metric(run_id, "relecture_bien_places", bien)
            client.set_tag(run_id, "relu_par", par)
            if revue:
                client.set_tag(run_id, "verdict", "revue")
        except Exception as exc:
            print(f"attention : relecture non recopiée dans MLflow ({exc})")


def _evaluer(chemin: Path, config_path: Path, evaluation_path: Path) -> None:
    """La CI : les réglages de la PR sur l'instantané. Sortie 0 accepte/revue, 1 recale, 2 erreur.

    Sans base ni MLflow : tout est dans les fichiers.
    """
    from gazette.clustering import charger_config
    from gazette.evaluation import charger_evaluation
    from gazette.instantane import evaluer_instantane, lire_instantane, resume_markdown

    try:
        inst = lire_instantane(chemin)
        mesures, verdict = evaluer_instantane(
            inst, charger_config(config_path), charger_evaluation(evaluation_path)
        )
    except (OSError, ValueError) as exc:
        print(f"évaluation impossible : {exc}", file=sys.stderr)
        sys.exit(2)
    age = (datetime.now(UTC).date() - inst.jour).days
    if age > 3:
        print(f"attention : instantané du {inst.jour:%d/%m/%Y} ({age} jours) ; gazette instantane")
    print(f"instantané du {inst.jour:%d/%m/%Y} : {len(inst.ids)} articles")
    for nom, valeur in mesures.items():
        print(f"  {nom:<22} {valeur:g}")
    print(f"verdict : {verdict.statut}")
    for raison in verdict.raisons:
        print(f"  - {raison}")
    resume = os.environ.get("GITHUB_STEP_SUMMARY")
    if resume:
        with open(resume, "a", encoding="utf-8") as fichier:
            fichier.write(resume_markdown(inst, mesures, verdict))
    sys.exit(1 if verdict.statut == "recale" else 0)


def _instantane(settings: Settings, fin: datetime, sortie: Path) -> None:
    """Exporte les vecteurs de la fenêtre qui finit à `fin` (version en service) : la CI s'en
    sert pour évaluer une PR de réglages. Les vecteurs absents du cache sont calculés."""
    from gazette.clustering import config_depuis_octets
    from gazette.db import CacheBase, articles_fenetre
    from gazette.instantane import Instantane, ecrire_instantane
    from gazette.registre import RegistreErreur, version_en_service
    from gazette.vecteurs import encodeur_st, vectoriser

    with psycopg.connect(settings.database_url) as conn:
        try:
            version = version_en_service(conn)
        except RegistreErreur as exc:
            sys.exit(f"{exc} (lancez d'abord gazette regrouper)")
        config = config_depuis_octets(version.yaml.encode("utf-8"))
        articles = articles_fenetre(conn, fin - timedelta(hours=config.fenetre_heures), fin)
        if not articles:
            sys.exit("aucun article dans la fenêtre : rien à exporter")
        textes = {a.id: a.texte for a in articles}
        encodeur = encodeur_st(config.modele_nom, config.modele_revision)
        vecteurs, calcules = vectoriser(textes, CacheBase(conn), encodeur, config.modele)
        conn.commit()
    ids = sorted(vecteurs)
    inst = Instantane(jour_paris(fin), ids, np.vstack([vecteurs[i] for i in ids]), config.modele)
    ecrire_instantane(sortie, inst)
    print(
        f"{sortie} : {len(ids)} articles du {inst.jour:%d/%m/%Y} ({calcules} vecteurs calculés),"
        f" {sortie.stat().st_size // 1024} Ko, version {version.version}"
    )


def main(argv: list[str] | None = None) -> None:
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
    sub.add_parser("versions", help="le registre : versions, statuts, historique (TD 6)")
    promo = sub.add_parser("promouvoir", help="mettre une version connue en service")
    promo.add_argument("version", type=int)
    retour = sub.add_parser("retour-arriere", help="remettre en service la version précédente")
    for p in (promo, retour):
        p.add_argument("--par", default=_par_defaut(), help="qui décide (défaut : $USER)")
        p.add_argument("--raison", help="pourquoi (écrit dans l'historique)")
    relire = sub.add_parser("relire", help="juger à la main un échantillon du run du jour")
    relire.add_argument("jour", nargs="?", type=date.fromisoformat, help="AAAA-MM-JJ")
    relire.add_argument("--par", default=_par_defaut())
    evaluer = sub.add_parser("evaluer", help="juger des réglages sur l'instantané (CI)")
    evaluer.add_argument("--instantane", type=Path, default=Path("evaluation/instantane.npz"))
    evaluer.add_argument("--config", type=Path, default=Path("config/clustering.yaml"))
    evaluer.add_argument("--evaluation", type=Path, default=Path("config/evaluation.yaml"))
    instantane = sub.add_parser("instantane", help="exporter les vecteurs d'hier pour la CI")
    instantane.add_argument(
        "--fin", type=datetime.fromisoformat, help="fin de la fenêtre (défaut : maintenant)"
    )
    instantane.add_argument("--sortie", type=Path, default=Path("evaluation/instantane.npz"))
    fd = sub.add_parser("faits-divers", help="les faits divers récents, par commune ou département")
    fd.add_argument("--commune", help="nom exact de la commune (« Toulouse », « Saint-Brieuc »)")
    fd.add_argument("--departement", help="code du département (« 31 », « 2A »)")
    fd.add_argument("--heures", type=int, default=24, help="fenêtre, en heures (24 par défaut)")
    fd.add_argument(
        "--recalculer", action="store_true", help="reclasser tout le stock avant d'afficher"
    )
    args = parser.parse_args(argv)
    settings = Settings.from_env()

    if args.command == "migrate":
        migrer(settings.database_url)
    elif args.command == "ingest":
        from gazette.flows import ingest_feeds  # import tardif : Prefect est long à charger

        migrer(settings.database_url)
        ingest_feeds(sources_path=args.sources)
    elif args.command == "serve":
        from prefect import serve
        from prefect.schedules import Cron

        from gazette.flows import ingest_feeds, regrouper_themes

        migrer(settings.database_url)
        # deux déploiements : le passage planifié, et les thèmes à la demande (bouton « Run »).
        # limit=1 : un seul run à la fois. Au redémarrage, Prefect rattrape les passages
        # manqués ; lancés ensemble, ils triaient les mêmes articles en parallèle (vu le 01/12).
        serve(
            ingest_feeds.to_deployment(
                name="toutes-les-30-min", schedules=[Cron(PLANNING, timezone="Europe/Paris")]
            ),
            regrouper_themes.to_deployment(name="a-la-demande"),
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
    elif args.command == "versions":
        _versions(settings)
    elif args.command == "promouvoir":
        _changer_version(settings, args.version, args.par, args.raison)
    elif args.command == "retour-arriere":
        _changer_version(settings, None, args.par, args.raison)
    elif args.command == "relire":
        _relire(settings, args.jour, args.par)
    elif args.command == "evaluer":
        _evaluer(args.instantane, args.config, args.evaluation)
    elif args.command == "instantane":
        fin = args.fin or datetime.now(UTC)
        _instantane(settings, fin if fin.tzinfo else fin.replace(tzinfo=UTC), args.sortie)
    elif args.command == "faits-divers":
        _faits_divers(settings, args)


if __name__ == "__main__":
    main()
