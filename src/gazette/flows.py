"""Flow Prefect : un passage = collecte (TD 3), puis tri, contrôles, rapport et purge (TD 4),
puis, une fois par jour, le regroupement en thèmes (TD 5)."""

import time
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

import httpx
import psycopg
from prefect import flow, get_run_logger, task
from prefect.artifacts import create_markdown_artifact, create_table_artifact
from prefect.cache_policies import NO_CACHE

from gazette.alerte import changements, envoyer_discord, raison_echec
from gazette.clustering import charger_config, config_depuis_octets
from gazette.collect import Bilan, EtatSource, apres_passage, collecter, ligne_journal, ligne_totaux
from gazette.config import Settings
from gazette.controles import ResultatControle, enregistrer_controles, etats_precedents, verifier
from gazette.db import (
    enregistrer_etat,
    jour_dernier_regroupement,
    lire_etats,
    synchroniser_sources,
    version_production,
)
from gazette.evaluation import charger_evaluation
from gazette.faits_divers import dessiner_arbre
from gazette.journal import ecrire_evenement, evenement_passage, evenement_source
from gazette.modele_themes import NOM_MODELE
from gazette.qualite import purger, reperer_faits_divers, trier_lot
from gazette.rapport import calculer_stats, construire_rapport, ecrire_rapport, jour_paris
from gazette.regles import ConfigQualite, charger_regles
from gazette.regroupement import RegroupementEnCours, lien_run, regrouper_depuis_base
from gazette.sources import load_sources
from gazette.themes import RunTermine, doit_regrouper


# Pas de `retries` Prefect : la reprise est faite dans fetch.telecharger, qui sait distinguer
# une panne passagère (503 : on réessaie) d'une panne définitive (404 : on n'insiste pas).
@task(name="collecter-source", task_run_name="collecter-{etat.source.slug}")
def collecter_source(etat: EtatSource, settings: Settings, maintenant: datetime) -> Bilan:
    return collecter(
        etat,
        data_dir=settings.data_dir,
        user_agent=settings.user_agent,
        timeout=settings.http_timeout,
        maintenant=maintenant,
    )


# Les tâches du TD 4 ouvrent leur propre connexion ; NO_CACHE : un passage ne doit jamais
# réutiliser le résultat d'un passage précédent.
@task(name="trier-nouveaux", cache_policy=NO_CACHE)
def trier_nouveaux(settings: Settings, config: ConfigQualite, passage: datetime) -> tuple[int, int]:
    logger = get_run_logger()
    with psycopg.connect(settings.database_url) as conn:
        decisions, erreurs = trier_lot(conn, settings.data_dir, config, passage)
    for erreur in erreurs:
        logger.error(erreur)
    gardes = sum(d.regle is None for d in decisions)
    rejetes = len(decisions) - gardes
    logger.info(f"tri : {gardes} gardés, {rejetes} rejetés")
    return gardes, rejetes


@task(name="reperer-faits-divers", cache_policy=NO_CACHE)
def reperer_faits_divers_du_passage(settings: Settings, passage: datetime) -> int:
    """Les faits divers parmi les articles gardés à ce passage (écartés ensuite des thèmes)."""
    with psycopg.connect(settings.database_url) as conn:
        faits, examines = reperer_faits_divers(conn, settings.faits_divers_path, passage)
    localises = sum(1 for f in faits if f.lieu and f.lieu.commune)
    get_run_logger().info(
        f"faits divers : {len(faits)} sur {examines} article(s), dont {localises} avec commune"
    )
    return len(faits)


@task(name="controler-qualite", cache_policy=NO_CACHE)
def controler_qualite(
    settings: Settings, config: ConfigQualite, passage: datetime
) -> list[ResultatControle]:
    """Vérifie les faits, garde l'historique, et alerte Discord si un contrôle change d'état.

    Un contrôle faux ne fait pas échouer le passage : il écrit une ligne ERROR et alerte.
    """
    logger = get_run_logger()
    with psycopg.connect(settings.database_url) as conn:
        precedents = etats_precedents(conn)  # lu AVANT d'enregistrer ce passage
        resultats = verifier(conn, settings.data_dir, passage, config.controles)
        enregistrer_controles(conn, passage, resultats)
    for r in resultats:
        if not r.ok:
            logger.error(f"{r.id} : {r.valeur:g} (seuil {r.seuil:g}) — {r.message}")
    create_table_artifact(
        key="controles-qualite",
        table=[asdict(r) for r in resultats],
        description="Contrôles de qualité du dernier passage",
    )
    messages = changements(precedents, resultats)
    if messages:
        if not settings.discord_webhook_url:
            logger.warning("alerte non envoyée : DISCORD_WEBHOOK_URL absent")
        else:
            try:
                envoyer_discord(settings.discord_webhook_url, "\n".join(messages))
                logger.info(f"alerte envoyée sur Discord ({len(messages)} changement(s))")
            except httpx.HTTPError as exc:
                logger.error(f"alerte non envoyée : {raison_echec(exc)}")
    return resultats


@task(name="rapport-qualite", cache_policy=NO_CACHE)
def rapport_qualite(
    settings: Settings, passage: datetime, resultats: list[ResultatControle]
) -> str:
    jour = jour_paris(passage)
    with psycopg.connect(settings.database_url) as conn:
        stats = calculer_stats(conn, passage, jour, resultats)
    texte = construire_rapport(stats)
    chemin = ecrire_rapport(settings.rapports_dir, jour, texte)
    create_markdown_artifact(key="rapport-qualite", markdown=texte, description=chemin.name)
    get_run_logger().info(f"rapport : {chemin}")
    return str(chemin)


@task(name="purger", cache_policy=NO_CACHE)
def purger_anciens(settings: Settings, config: ConfigQualite, passage: datetime) -> dict:
    with psycopg.connect(settings.database_url) as conn:
        purges = purger(conn, settings.data_dir, passage, config.purge_jours)
    get_run_logger().info(
        f"purge (plus de {config.purge_jours} jours) : {purges['bruts']} fichier(s) brut(s), "
        f"{purges['rejets']} rejet(s), {purges['journal']} journal(aux)"
    )
    return purges


def markdown_themes(run: RunTermine, lien: str) -> str:
    m = run.metriques
    lignes = [
        f"# Thèmes du {run.jour:%d/%m/%Y}",
        "",
        f"{int(m['nb_articles'])} articles, {int(m['nb_themes'])} thèmes, "
        f"{m['part_bruit']:.0%} de bruit — [run MLflow {run.run_id}]({lien}), "
        f"modèle `{NOM_MODELE}` v{run.version_modele}",
    ]
    if run.verdict is not None:
        lignes += ["", f"verdict : **{run.verdict.statut}**, version {run.version}"]
        lignes += [f"- {r}" for r in run.verdict.raisons]
        if run.verdict.statut == "recale":
            lignes += ["", "recalé : thèmes d'hier conservés"]
            return "\n".join(lignes)
    lignes += ["", "| thème | articles | mots-clés |", "|---|---:|---|"]
    for t in sorted(run.regroupement.themes, key=lambda t: -t.taille):
        lignes.append(f"| {t.nom} | {t.taille} | {', '.join(t.mots_cles[:6])} |")
    if run.themes_faits_divers:
        arbre = [(t.numero, t.parent, t.nom, t.taille) for t in run.themes_faits_divers]
        lignes += ["", "## Faits divers (hors thèmes)", "", "```", *dessiner_arbre(arbre), "```"]
    return "\n".join(lignes)


def themes_a_faire(settings: Settings, passage: datetime) -> bool:
    """Vrai au premier passage du jour après l'heure prévue, tant qu'il n'y a pas de run du jour.

    L'heure est celle de la version en service (registre) ; le fichier sert tant qu'il est vide.
    """
    with psycopg.connect(settings.database_url) as conn:
        dernier = jour_dernier_regroupement(conn)
        version = version_production(conn)
    if version is not None:
        config = config_depuis_octets(version.yaml.encode("utf-8"))
    else:
        config = charger_config(settings.clustering_path)
    return doit_regrouper(passage, dernier, config.heure)


@task(name="calculer-themes", cache_policy=NO_CACHE)
def calculer_themes(settings: Settings, passage: datetime, declencheur: str) -> RunTermine | None:
    """Version en service → vecteurs → BERTopic → MLflow → verdict → base (sauf si recalé)."""
    logger = get_run_logger()
    config_eval = charger_evaluation(settings.evaluation_path)
    try:
        run, nb = regrouper_depuis_base(settings, config_eval, passage, declencheur)
    except RegroupementEnCours as exc:
        logger.info(f"thèmes : {exc}")
        return None
    if run is None:
        logger.warning(f"thèmes : pas assez d'articles ({nb}) ; pas de run")
        return None
    m = run.metriques
    logger.info(
        f"thèmes : {int(m['nb_themes'])} thèmes sur {int(m['nb_articles'])} articles, "
        f"{m['part_bruit']:.0%} de bruit, {m['duree_s']} s "
        f"(vecteurs {m['duree_vecteurs_s']} s, regroupement {m['duree_regroupement_s']} s, "
        f"registre {m['duree_registre_s']} s) — run {run.run_id}, "
        f"modèle {NOM_MODELE} v{run.version_modele}"
    )
    signaler_verdict(settings, run, logger)
    return run


def signaler_verdict(settings: Settings, run: RunTermine, logger) -> None:
    """Le verdict dans le journal (INFO, WARNING ou ERROR) et, s'il faut agir, sur Discord."""
    verdict = run.verdict
    texte = f"thèmes du {run.jour:%d/%m/%Y} : {verdict.statut} (version {run.version})"
    if verdict.raisons:
        texte += " — " + " ; ".join(verdict.raisons)
    niveau = {"accepte": logger.info, "revue": logger.warning, "recale": logger.error}
    niveau[verdict.statut](texte)
    if verdict.statut == "accepte" or not settings.discord_webhook_url:
        return
    message = {"revue": "🟠 à revoir", "recale": "🔴 recalé (thèmes d'hier conservés)"}
    try:
        envoyer_discord(settings.discord_webhook_url, f"{message[verdict.statut]} — {texte}")
    except httpx.HTTPError as exc:
        logger.warning(f"alerte Discord non envoyée : {raison_echec(exc)}")


@flow(name="regrouper-themes", flow_run_name="themes-{declencheur}")
def regrouper_themes(declencheur: str = "manuel") -> str | None:
    """Les thèmes des dernières 24 h, tout de suite. Renvoie l'id du run MLflow (None : pas de run).

    Lancé par `ingest-feeds` une fois par jour (declencheur=pipeline), par `gazette regrouper`,
    ou par le bouton « Run » du déploiement regrouper-themes/a-la-demande dans l'UI Prefect.
    """
    settings = Settings.from_env()
    run = calculer_themes(settings, datetime.now(UTC), declencheur)
    if run is None:
        return None
    lien = lien_run(settings.mlflow_tracking_uri, run.run_id)
    create_markdown_artifact(
        key="themes-du-jour", markdown=markdown_themes(run, lien), description=lien
    )
    return run.run_id


@flow(name="ingest-feeds")
def ingest_feeds(sources_path: str | None = None) -> dict[str, dict]:
    """Collecte chaque source active, puis trie, contrôle, rapporte et purge.

    Une source en échec n'empêche ni les autres d'être collectées, ni le tri. Le run finit en
    échec (rouge dans Prefect) si au moins une source a échoué pendant ce passage.
    """
    logger = get_run_logger()
    settings = Settings.from_env()
    toutes = load_sources(Path(sources_path) if sources_path else settings.sources_path, False)
    maintenant = datetime.now(UTC)
    debut = time.perf_counter()

    with psycopg.connect(settings.database_url) as conn:
        synchroniser_sources(conn, toutes)
        etats = lire_etats(conn, [s for s in toutes if s.actif])

        # une tâche par source : chaque source est un éditeur différent, donc une seule
        # requête à la fois par éditeur (pas de « parallélisme sauvage »)
        futures = {
            etat.source.name: collecter_source.submit(etat, settings, maintenant)
            for etat in etats
            if not etat.en_sommeil
        }

        bilans: dict[str, Bilan] = {}
        for etat in etats:
            if etat.en_sommeil:
                bilan, nouvel_etat = Bilan("sommeil"), etat
                # à chaque passage, pour que quelqu'un le voie
                logger.error(ligne_journal(etat, bilan))
            else:
                bilan = futures[etat.source.name].result()
                nouvel_etat = apres_passage(etat, bilan, maintenant)
                enregistrer_etat(conn, nouvel_etat)
                log = logger.error if bilan.statut == "echec" else logger.info
                log(ligne_journal(nouvel_etat, bilan))
            # la même information, en JSON, pour les programmes (data/journal/)
            ecrire_evenement(settings.data_dir, evenement_source(nouvel_etat, bilan, maintenant))
            bilans[etat.source.name] = bilan

    logger.info(ligne_totaux(list(bilans.values())))
    ecrire_evenement(
        settings.data_dir,
        evenement_passage(list(bilans.values()), maintenant, time.perf_counter() - debut),
    )

    # TD 4. Les règles sont lues APRÈS la collecte : un regles.toml cassé fait échouer le
    # passage avec un message clair, mais les articles du passage sont déjà collectés.
    config = charger_regles(settings.regles_path)
    trier_nouveaux(settings, config, maintenant)
    reperer_faits_divers_du_passage(settings, maintenant)
    resultats = controler_qualite(settings, config, maintenant)
    rapport_qualite(settings, maintenant, resultats)
    purger_anciens(settings, config, maintenant)
    # TD 5 : après le nettoyage, et seulement au premier passage du jour après 7 h. Un
    # regroupement raté écrit une ligne ERROR mais ne fait pas échouer le passage (la collecte
    # est faite) ; comme il n'y a toujours pas de run du jour, il est retenté au passage suivant.
    try:
        if themes_a_faire(settings, maintenant):
            regrouper_themes(declencheur="pipeline")
    except Exception:
        logger.exception("thèmes non calculés ; nouvel essai au passage suivant")

    echecs = [nom for nom, b in bilans.items() if b.statut == "echec"]
    if echecs:
        raise RuntimeError(f"Sources en échec pendant ce passage : {', '.join(echecs)}")
    return {nom: asdict(b) for nom, b in bilans.items()}
