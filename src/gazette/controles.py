"""Contrôles de qualité : des faits vérifiés sur les vraies données, après chaque passage.

La décision (vrai ou faux, et pourquoi) est prise par des fonctions pures, testées ; `verifier`
ne fait qu'aller chercher les chiffres en SQL. Seuils : section [controles] de regles.toml.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import psycopg


@dataclass(frozen=True)
class ResultatControle:
    id: str
    ok: bool
    valeur: float
    seuil: float
    message: str


def controle_zero(id: str, nombre: int, quoi: str) -> ResultatControle:
    """Un fait qui doit compter zéro cas."""
    message = f"{nombre} {quoi}" if nombre else f"aucun : {quoi}"
    return ResultatControle(id, nombre == 0, nombre, 0, message)


def controle_taux_rejet(
    par_source: Mapping[str, tuple[int, int]], seuil: float, min_entres: int
) -> ResultatControle:
    """Aucune source ne doit perdre plus de `seuil` de ses articles (règle trop gourmande ?).

    `par_source` : source → (entrés, rejetés). Une source avec moins de `min_entres` articles
    n'est pas jugée : 2 rejets sur 2 ne veulent rien dire.
    """
    jugees = {s: (e, r) for s, (e, r) in par_source.items() if e >= min_entres}
    if not jugees:
        message = f"aucune source avec au moins {min_entres} articles sur 24 h"
        return ResultatControle("C03_taux_rejet_source", True, 0, seuil, message)
    taux = {s: r / e for s, (e, r) in jugees.items()}
    fautives = sorted((s for s in taux if taux[s] > seuil), key=lambda s: -taux[s])

    def decrire(s: str) -> str:
        return f"{s} {round(taux[s] * 100)} % ({jugees[s][1]}/{jugees[s][0]})"

    if fautives:
        message = ", ".join(decrire(s) for s in fautives)
    else:
        message = f"le plus haut : {decrire(max(taux, key=taux.__getitem__))}"
    pire = round(max(taux.values()), 4)
    return ResultatControle("C03_taux_rejet_source", not fautives, pire, seuil, message)


def controle_fraicheur(nombre: int, heures: float) -> ResultatControle:
    """La collecte amène-t-elle encore des articles ?"""
    if nombre:
        message = f"{nombre} article(s) collecté(s) depuis {heures:g} h"
    else:
        message = f"aucun article collecté depuis {heures:g} h"
    return ResultatControle("C05_fraicheur", nombre >= 1, nombre, 1, message)


def _compter(conn: psycopg.Connection, sql: str, *params: object) -> int:
    return conn.execute(sql, params).fetchone()[0]


TAUX_PAR_SOURCE = """
SELECT source, count(*), count(*) FILTER (WHERE rejete)
FROM (SELECT source, false AS rejete FROM articles_propres WHERE recupere_le >= %s
      UNION ALL
      SELECT source, true FROM rejets WHERE recupere_le >= %s) AS entres
GROUP BY source
"""
FRAICHEUR = """
SELECT (SELECT count(*) FROM articles_propres WHERE recupere_le >= %s)
     + (SELECT count(*) FROM rejets WHERE recupere_le >= %s)
"""


def verifier(
    conn: psycopg.Connection, data_dir: Path, maintenant: datetime, seuils: Mapping[str, float]
) -> list[ResultatControle]:
    """Les six contrôles, de C01 à C06."""
    futur = maintenant + timedelta(minutes=seuils["date_future_tolerance_minutes"])
    depuis_24h = maintenant - timedelta(hours=24)
    depuis_fraicheur = maintenant - timedelta(hours=seuils["fraicheur_heures"])
    depuis_tracabilite = maintenant - timedelta(days=seuils["tracabilite_jours"])

    lignes = conn.execute(TAUX_PAR_SOURCE, (depuis_24h, depuis_24h)).fetchall()
    par_source = {source: (entres, rejetes) for source, entres, rejetes in lignes}
    chemins = conn.execute(
        "SELECT chemin_brut FROM articles_propres WHERE recupere_le >= %s",
        (depuis_tracabilite,),
    ).fetchall()
    manquants = sum(not (data_dir / chemin).exists() for (chemin,) in chemins)

    return [
        controle_zero(
            "C01_aucune_date_future",
            _compter(conn, "SELECT count(*) FROM articles_propres WHERE publie_le > %s", futur),
            "article(s) propre(s) daté(s) dans le futur",
        ),
        controle_zero(
            "C02_aucun_titre_vide",
            _compter(conn, "SELECT count(*) FROM articles_propres WHERE trim(titre) = ''"),
            "article(s) propre(s) au titre vide",
        ),
        controle_taux_rejet(
            par_source, seuils["taux_rejet_max"], int(seuils["taux_rejet_min_entres"])
        ),
        controle_zero(
            "C04_propre_ou_rejete",
            _compter(conn, "SELECT count(*) FROM articles_propres JOIN rejets USING (id)"),
            "article(s) à la fois gardé(s) et rejeté(s)",
        ),
        controle_fraicheur(
            _compter(conn, FRAICHEUR, depuis_fraicheur, depuis_fraicheur),
            seuils["fraicheur_heures"],
        ),
        controle_zero("C06_tracabilite", manquants, "article(s) propre(s) sans fichier brut"),
    ]


def etats_precedents(conn: psycopg.Connection) -> dict[str, bool]:
    """Le dernier état connu de chaque contrôle (pour n'alerter que sur un changement)."""
    cur = conn.execute(
        "SELECT DISTINCT ON (controle) controle, ok FROM controles ORDER BY controle, passage DESC"
    )
    return dict(cur.fetchall())


def enregistrer_controles(
    conn: psycopg.Connection, passage: datetime, resultats: Sequence[ResultatControle]
) -> None:
    with conn.cursor() as cur:
        for r in resultats:
            cur.execute(
                "INSERT INTO controles (passage, controle, ok, valeur, seuil, message)"
                " VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                (passage, r.id, r.ok, r.valeur, r.seuil, r.message),
            )
    conn.commit()
