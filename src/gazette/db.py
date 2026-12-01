"""SQL du projet : migrations (Alembic), table `sources`, tables du tri (TD 4) et des thèmes (TD 5).

Les contrôles et le rapport gardent leurs requêtes de lecture près d'eux (controles.py,
rapport.py).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

import numpy as np
import psycopg
from alembic import command
from alembic.config import Config
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from gazette.collect import EtatSource
from gazette.evaluation import JourEvalue, Verdict
from gazette.faits_divers import ArticleAClasser, FaitDivers
from gazette.normalisation import mots_titre
from gazette.sources import Source
from gazette.themes import ArticleFenetre, RunTermine
from gazette.tri import Decision, Garde
from gazette.vecteurs import texte_article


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
            cur.execute(PROPRE if d.regle is None else REJET, _valeurs(d, traite_le))
    conn.commit()


def _valeurs(d: Decision, traite_le: datetime) -> dict[str, Any]:
    a = d.article
    return {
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


PROPRE_A_JOUR = PROPRE.replace(
    "ON CONFLICT (id) DO NOTHING",
    "ON CONFLICT (id) DO UPDATE SET source = EXCLUDED.source, lien = EXCLUDED.lien,"
    " titre = EXCLUDED.titre, extrait = EXCLUDED.extrait, publie_le = EXCLUDED.publie_le,"
    " date_estimee = EXCLUDED.date_estimee, rubrique = EXCLUDED.rubrique,"
    " chemin_brut = EXCLUDED.chemin_brut, recupere_le = EXCLUDED.recupere_le,"
    " traite_le = EXCLUDED.traite_le",
)


def textes_propres(conn: psycopg.Connection) -> dict[str, tuple[str, str]]:
    """{id: (titre, extrait)} de tous les articles propres."""
    cur = conn.execute("SELECT id, titre, extrait FROM articles_propres")
    return {i: (t, e) for i, t, e in cur.fetchall()}


def remplacer_tri(
    conn: psycopg.Connection,
    decisions: Sequence[Decision],
    traite_le: datetime,
    vecteurs_perimes: Sequence[str],
) -> None:
    """Remplace le tri par `decisions` (gazette retrier), en une transaction.

    Pas de TRUNCATE : `embeddings` et `articles_themes` (TD 5) pointent vers articles_propres.
    Un article qui reste propre garde sa ligne, donc son vecteur et ses thèmes passés ; un article
    devenu rejeté quitte articles_propres (et, en cascade, ses vecteurs et ses affectations).
    """
    rejetes = [d.article.id for d in decisions if d.regle is not None]
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("DELETE FROM rejets")
        cur.execute("DELETE FROM articles_propres WHERE id = ANY(%s)", (rejetes,))
        cur.execute("DELETE FROM embeddings WHERE article_id = ANY(%s)", (list(vecteurs_perimes),))
        for d in decisions:
            cur.execute(PROPRE_A_JOUR if d.regle is None else REJET, _valeurs(d, traite_le))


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


# --- TD 5 : vecteurs et thèmes -----------------------------------------------------------------


class CacheBase:
    """Le cache des vecteurs dans la table `embeddings` (même contrat que vecteurs.CacheMemoire)."""

    def __init__(self, conn: psycopg.Connection) -> None:
        self.conn = conn

    def lire(self, ids: list[str], modele: str) -> dict[str, np.ndarray]:
        cur = self.conn.execute(
            "SELECT article_id, vecteur FROM embeddings WHERE modele = %s AND article_id = ANY(%s)",
            (modele, ids),
        )
        return {i: np.asarray(v, dtype=np.float32) for i, v in cur.fetchall()}

    def ecrire(self, vecteurs: dict[str, np.ndarray], modele: str) -> None:
        with self.conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO embeddings (article_id, modele, vecteur) VALUES (%s, %s, %s)"
                " ON CONFLICT DO NOTHING",
                [(i, modele, [float(x) for x in v]) for i, v in vecteurs.items()],
            )
        self.conn.commit()


def articles_fenetre(
    conn: psycopg.Connection, debut: datetime, fin: datetime
) -> list[ArticleFenetre]:
    """Les articles propres publiés dans [debut, fin[, triés par id, SANS les faits divers :
    un fait divers est un événement isolé, il ne fait pas un thème (voir faits_divers.py)."""
    cur = conn.execute(
        "SELECT id, source, titre, extrait FROM articles_propres a"
        " WHERE publie_le >= %s AND publie_le < %s"
        " AND NOT EXISTS (SELECT 1 FROM faits_divers f WHERE f.article_id = a.id)"
        " ORDER BY id",
        (debut, fin),
    )
    return [ArticleFenetre(i, s, t, texte_article(t, e)) for i, s, t, e in cur.fetchall()]


VERROU_REGROUPEMENT = 5_2026_12_01  # identifiant arbitraire, propre à la gazette


def prendre_verrou_regroupement(conn: psycopg.Connection) -> bool:
    """Un seul regroupement à la fois (pipeline ou `gazette regrouper`) : deux runs simultanés
    chargent deux fois le modèle et peuvent saturer la mémoire de Docker (vu le 01/12/2026).

    Verrou consultatif PostgreSQL : rendu tout seul quand la connexion se ferme, même si le
    processus plante. Renvoie False si un autre regroupement le tient déjà.
    """
    return conn.execute("SELECT pg_try_advisory_lock(%s)", (VERROU_REGROUPEMENT,)).fetchone()[0]


def jour_dernier_regroupement(conn: psycopg.Connection) -> date | None:
    """Le dernier jour qui a eu son run, recalé compris (TD 6 : la table evaluations)."""
    return conn.execute("SELECT max(jour) FROM evaluations").fetchone()[0]


def enregistrer_regroupement(
    conn: psycopg.Connection, run: RunTermine, version: int | None = None
) -> None:
    """Le run, ses thèmes et ses affectations, en une seule transaction."""
    r, m = run.regroupement, run.metriques
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "INSERT INTO regroupements (run_id, jour, fenetre_debut, fenetre_fin, nb_articles,"
            " hash_entree, nb_themes, part_bruit, version_modele, version)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                run.run_id,
                run.jour,
                run.fenetre_debut,
                run.fenetre_fin,
                int(m["nb_articles"]),
                run.hash_entree,
                int(m["nb_themes"]),
                m["part_bruit"],
                run.version_modele,
                version,
            ),
        )
        ids: dict[int, int] = {}
        # les sujets, puis l'arbre des faits divers (parents avant enfants : parent_id est connu)
        for t in [*r.themes, *run.themes_faits_divers]:
            cur.execute(
                "INSERT INTO themes (run_id, numero, nom, mots_cles, taille, type, parent_id,"
                " departement) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)"
                " RETURNING id",
                (
                    run.run_id,
                    t.numero,
                    t.nom,
                    list(t.mots_cles),
                    t.taille,
                    t.type,
                    ids[t.parent] if t.parent is not None else None,
                    t.departement,
                ),
            )
            ids[t.numero] = cur.fetchone()[0]
        cur.executemany(
            "INSERT INTO articles_themes (run_id, article_id, theme_id, probabilite)"
            " VALUES (%s, %s, %s, %s)",
            [
                (run.run_id, a.article_id, ids.get(a.numero), a.probabilite)
                for a in [*r.affectations, *run.affectations_faits_divers]
            ],
        )


def themes_du_jour(
    conn: psycopg.Connection, jour: date | None = None
) -> tuple[dict[str, Any], list[dict[str, Any]]] | None:
    """Le dernier run du `jour` (du plus récent si None) et ses thèmes, les plus gros d'abord."""
    with conn.cursor(row_factory=dict_row) as cur:
        if jour is None:
            cur.execute("SELECT * FROM regroupements ORDER BY jour DESC, cree_le DESC LIMIT 1")
        else:
            cur.execute(
                "SELECT * FROM regroupements WHERE jour = %s ORDER BY cree_le DESC LIMIT 1",
                (jour,),
            )
        run = cur.fetchone()
        if run is None:
            return None
        cur.execute(
            "SELECT t.id, t.numero, t.nom, t.mots_cles, t.taille, t.type, t.departement,"
            " p.numero AS parent FROM themes t"
            " LEFT JOIN themes p ON p.id = t.parent_id WHERE t.run_id = %s"
            " ORDER BY t.type <> 'sujet', CASE WHEN t.type = 'sujet' THEN -t.taille END, t.numero",
            (run["run_id"],),
        )
        return run, cur.fetchall()


# --- TD 6 : registre des versions, évaluations, relectures -------------------------------------


@dataclass(frozen=True)
class VersionModele:
    version: int
    empreinte: str
    parametres: dict[str, Any]
    yaml: str
    statut: str  # candidat | production | retiree
    origine: str
    commit: str | None
    auteur: str | None
    promue_le: datetime | None
    par_qui: str | None


COLONNES_VERSION = (
    "version, empreinte, parametres, yaml, statut, origine, commit, auteur, promue_le, par_qui"
)


def _versions(conn: psycopg.Connection, where: str, params: tuple = ()) -> list[VersionModele]:
    cur = conn.execute(f"SELECT {COLONNES_VERSION} FROM versions_modele {where}", params)
    return [VersionModele(*ligne) for ligne in cur.fetchall()]


def inserer_version(
    conn: psycopg.Connection,
    empreinte: str,
    parametres: dict[str, Any],
    yaml: str,
    origine: str,
    commit: str | None,
    auteur: str | None,
) -> int:
    """Une nouvelle version, au statut candidat. Renvoie son numéro."""
    return conn.execute(
        "INSERT INTO versions_modele (empreinte, parametres, yaml, statut, origine, commit, auteur)"
        " VALUES (%s, %s, %s, 'candidat', %s, %s, %s) RETURNING version",
        (empreinte, Jsonb(parametres), yaml, origine, commit, auteur),
    ).fetchone()[0]


def version_par_empreinte(conn: psycopg.Connection, empreinte: str) -> VersionModele | None:
    trouvees = _versions(conn, "WHERE empreinte = %s", (empreinte,))
    return trouvees[0] if trouvees else None


def version_par_numero(conn: psycopg.Connection, version: int) -> VersionModele | None:
    trouvees = _versions(conn, "WHERE version = %s", (version,))
    return trouvees[0] if trouvees else None


def version_production(conn: psycopg.Connection) -> VersionModele | None:
    """La version en service : celle que le pipeline utilise au prochain run."""
    trouvees = _versions(conn, "WHERE statut = 'production'")
    return trouvees[0] if trouvees else None


def lister_versions(conn: psycopg.Connection) -> list[VersionModele]:
    return _versions(conn, "ORDER BY version")


def changer_statut(
    conn: psycopg.Connection,
    version: int,
    a_statut: str,
    action: str,
    par_qui: str,
    raison: str | None,
) -> None:
    """Change le statut d'une version et l'écrit dans l'historique (date, auteur, raison).

    Pas de transaction ici : registre.py en ouvre une autour de plusieurs changements.
    """
    de_statut = conn.execute(
        "SELECT statut FROM versions_modele WHERE version = %s", (version,)
    ).fetchone()[0]
    if a_statut == "production":
        conn.execute(
            "UPDATE versions_modele SET statut = %s, promue_le = now(), par_qui = %s"
            " WHERE version = %s",
            (a_statut, par_qui, version),
        )
    else:
        conn.execute(
            "UPDATE versions_modele SET statut = %s WHERE version = %s", (a_statut, version)
        )
    conn.execute(
        "INSERT INTO historique_versions (version, de_statut, a_statut, action, par_qui, raison)"
        " VALUES (%s, %s, %s, %s, %s, %s)",
        (version, de_statut, a_statut, action, par_qui, raison),
    )


def historique_recent(conn: psycopg.Connection, n: int = 10) -> list[dict[str, Any]]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            "SELECT version, de_statut, a_statut, action, par_qui, raison, le"
            " FROM historique_versions ORDER BY id DESC LIMIT %s",
            (n,),
        )
        return cur.fetchall()


def versions_promues(conn: psycopg.Connection) -> list[int]:
    """Les versions passées en production, la plus récente d'abord (chacune une fois)."""
    lignes = conn.execute(
        "SELECT version FROM historique_versions WHERE a_statut = 'production' ORDER BY id DESC"
    ).fetchall()
    vues: list[int] = []
    for (version,) in lignes:
        if version not in vues:
            vues.append(version)
    return vues


def enregistrer_evaluation(
    conn: psycopg.Connection,
    run_id: str,
    jour: date,
    version: int | None,
    verdict: Verdict,
    metriques: dict[str, float],
    evaluation_empreinte: str,
) -> None:
    conn.execute(
        "INSERT INTO evaluations (run_id, jour, version, verdict, raisons, alertes, metriques,"
        " evaluation_empreinte) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
        (
            run_id,
            jour,
            version,
            verdict.statut,
            list(verdict.raisons),
            list(verdict.alertes),
            Jsonb(metriques),
            evaluation_empreinte,
        ),
    )


def jours_evalues(conn: psycopg.Connection, avant: date, n: int) -> list[JourEvalue]:
    """Les `n` derniers jours évalués avant `avant`, le plus récent d'abord ; pour chaque jour,
    le run le plus récent (un `gazette regrouper` du jour même remplace le précédent)."""
    cur = conn.execute(
        "SELECT DISTINCT ON (jour) jour, verdict, alertes, metriques FROM evaluations"
        " WHERE jour < %s ORDER BY jour DESC, cree_le DESC LIMIT %s",
        (avant, n),
    )
    return [JourEvalue(j, v, tuple(a), dict(m)) for j, v, a, m in cur.fetchall()]


def marquer_revue(conn: psycopg.Connection, run_id: str, raison: str) -> None:
    """Passe un run en « revue » (relecture humaine insuffisante), raison ajoutée."""
    conn.execute(
        "UPDATE evaluations SET verdict = 'revue', raisons = array_append(raisons, %s)"
        " WHERE run_id = %s",
        (raison, run_id),
    )


def enregistrer_relectures(
    conn: psycopg.Connection,
    run_id: str,
    lignes: list[tuple[str, int | None, str]],
    par_qui: str,
) -> None:
    """Les réponses d'une relecture : (article_id, theme_id ou None, « o » | « n » | « ? »)."""
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO relectures (run_id, article_id, theme_id, reponse, par_qui)"
            " VALUES (%s, %s, %s, %s, %s)",
            [(run_id, a, th, r, par_qui) for a, th, r in lignes],
        )


def dernier_run_accepte(conn: psycopg.Connection, version: int) -> str | None:
    """Le run le plus récent de cette version dont les thèmes ont été écrits (accepte ou revue)."""
    ligne = conn.execute(
        "SELECT run_id FROM evaluations WHERE version = %s AND verdict <> 'recale'"
        " ORDER BY cree_le DESC LIMIT 1",
        (version,),
    ).fetchone()
    return ligne[0] if ligne else None


def evaluation_existe(conn: psycopg.Connection, run_id: str) -> bool:
    """Faux pour un run d'avant le TD 6 (pas de verdict, donc pas de relecture possible)."""
    return (
        conn.execute("SELECT 1 FROM evaluations WHERE run_id = %s", (run_id,)).fetchone()
        is not None
    )


def echantillon_relecture(conn: psycopg.Connection, run_id: str, n: int) -> list[dict[str, Any]]:
    """`n` articles du run, tirés au hasard mais toujours les mêmes pour ce run (md5 du run_id) :
    deux personnes qui relisent le même jour voient le même échantillon."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            "SELECT a.article_id, a.theme_id, p.titre, p.source, t.nom"
            " FROM articles_themes a JOIN articles_propres p ON p.id = a.article_id"
            " LEFT JOIN themes t ON t.id = a.theme_id"
            " WHERE a.run_id = %s ORDER BY md5(%s || a.article_id) LIMIT %s",
            (run_id, run_id, n),
        )
        return cur.fetchall()


# --- TD 5 : faits divers -----------------------------------------------------------------------


def articles_a_classer(
    conn: psycopg.Connection, traite_le: datetime | None = None
) -> list[ArticleAClasser]:
    """Les articles propres triés à `traite_le` (un passage), ou tous si None (recalcul)."""
    sql = "SELECT id, titre, extrait, lien, rubrique FROM articles_propres"
    cur = (
        conn.execute(sql + " WHERE traite_le = %s", (traite_le,))
        if traite_le is not None
        else conn.execute(sql)
    )
    return [ArticleAClasser(*ligne) for ligne in cur.fetchall()]


def enregistrer_faits_divers(
    conn: psycopg.Connection, examines: Sequence[str], faits: Sequence[FaitDivers]
) -> None:
    """Remplace le classement des articles `examines` par `faits`, en une transaction."""
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("DELETE FROM faits_divers WHERE article_id = ANY(%s)", (list(examines),))
        cur.executemany(
            "INSERT INTO faits_divers (article_id, signal, commune, code_insee, departement)"
            " VALUES (%s, %s, %s, %s, %s)",
            [
                (
                    f.article_id,
                    f.signal,
                    f.lieu.commune.nom if f.lieu and f.lieu.commune else None,
                    f.lieu.commune.code_insee if f.lieu and f.lieu.commune else None,
                    f.lieu.departement if f.lieu else None,
                )
                for f in faits
            ],
        )


def faits_divers_recents(
    conn: psycopg.Connection,
    debut: datetime,
    fin: datetime,
    code_insee: str | None = None,
    departement: str | None = None,
) -> list[dict[str, Any]]:
    """Les faits divers publiés dans [debut, fin[, du plus récent au plus ancien.

    La requête du frontend : filtrés par commune (code INSEE) ou par département (code), ou tous.
    Filtrer par département rend aussi les faits divers dont seul le département est connu.
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            "SELECT a.id, a.source, a.titre, a.lien, a.publie_le, f.commune, f.code_insee,"
            " f.departement, f.signal"
            " FROM faits_divers f JOIN articles_propres a ON a.id = f.article_id"
            " WHERE a.publie_le >= %s AND a.publie_le < %s"
            " AND (%s::text IS NULL OR f.code_insee = %s)"
            " AND (%s::text IS NULL OR f.departement = %s)"
            " ORDER BY a.publie_le DESC",
            (debut, fin, code_insee, code_insee, departement, departement),
        )
        return cur.fetchall()


def faits_divers_du_run(
    conn: psycopg.Connection,
    run_id: str,
    code_insee: str | None = None,
    departement: str | None = None,
) -> list[dict[str, Any]]:
    """Les articles du cluster « Faits divers » d'un run : la requête du frontend.

    Filtrés par la commune ou le département de chaque fait divers (table faits_divers), quel que
    soit son nœud : un fait divers seul dans son département est sous « autres lieux », mais il
    sort bien quand on choisit sa ville. Chaque ligne dit son nœud (`groupe`).
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            "SELECT a.id, a.source, a.titre, a.lien, a.publie_le, t.nom AS groupe,"
            " f.commune, f.code_insee, f.departement"
            " FROM articles_themes x JOIN themes t ON t.id = x.theme_id"
            " JOIN articles_propres a ON a.id = x.article_id"
            " JOIN faits_divers f ON f.article_id = x.article_id"
            " WHERE x.run_id = %s AND t.type IN ('departement', 'autres')"
            " AND (%s::text IS NULL OR f.code_insee = %s)"
            " AND (%s::text IS NULL OR f.departement = %s)"
            " ORDER BY a.publie_le DESC",
            (run_id, code_insee, code_insee, departement, departement),
        )
        return cur.fetchall()
