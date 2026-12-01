"""Rapport de qualité : rapports/qualite-AAAA-MM-JJ.md, réécrit à chaque passage.

`construire_rapport` est pure (testée sur des chiffres connus) ; `calculer_stats` va chercher les
chiffres en SQL. Le « dernier passage » se lit sur `traite_le`, le cumul du jour sur `recupere_le`
(jour de Paris) : après un `gazette retrier`, tout a le même `traite_le`, mais le cumul du jour
reste juste.
"""

import os
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg

from gazette.controles import ResultatControle

PARIS = ZoneInfo("Europe/Paris")
ALERTE_SOURCE = 0.5  # ⚠️ dans le tableau par source au-delà de ce taux de rejet
# règles dont le détail change à chaque article (« publié 74 jours avant… », « même titre que… ») :
# dans « rejets les plus fréquents », on les regroupe par règle seule
DETAIL_VARIABLE = ("R03_date_future", "R04_perime", "R10_doublon_exact", "R11_doublon_approche")


@dataclass(frozen=True)
class StatsRapport:
    jour: date
    passage: datetime
    passage_gardes: int
    passage_rejetes: int
    jour_gardes: int
    jour_rejetes: int
    par_regle: list[tuple[str, int, list[str]]]  # (règle, rejets, jusqu'à 2 titres d'exemple)
    par_source: list[tuple[str, int, int]]  # (source, gardés, rejetés)
    croise: dict[tuple[str, str], int]  # (source, règle) → rejets
    top_details: list[tuple[str, str, int]]  # (règle, détail, nombre), les 5 plus fréquents
    controles: list[ResultatControle]


def jour_paris(instant: datetime) -> date:
    return instant.astimezone(PARIS).date()


def pourcent(n: int, total: int) -> str:
    return f"{round(n / total * 100)} %" if total else "—"


def _cellule(texte: str) -> str:
    # une barre verticale dans un titre couperait la ligne du tableau markdown
    return texte.replace("|", "\\|")


def _bilan(gardes: int, rejetes: int) -> str:
    entres = gardes + rejetes
    return f"{entres} entrés, {gardes} gardés, {rejetes} rejetés ({pourcent(rejetes, entres)})"


def construire_rapport(stats: StatsRapport) -> str:
    heure = stats.passage.astimezone(PARIS).strftime("%H:%M")
    lignes = [
        f"# Rapport de qualité — {stats.jour:%d/%m/%Y}",
        "",
        f"*Mis à jour au passage de {heure} (heure de Paris). Règles : `regles.toml` ; "
        "chaque règle est décrite dans `docs/qualite.md`.*",
        "",
        "## Dernier passage",
        "",
        _bilan(stats.passage_gardes, stats.passage_rejetes),
        "",
        "## Cumul du jour",
        "",
        _bilan(stats.jour_gardes, stats.jour_rejetes),
        "",
        "## Par règle",
        "",
        "Une règle qui rejette beaucoup : lire les exemples, est-elle trop gourmande ?",
        "",
        "| règle | rejets | exemples |",
        "|---|---|---|",
    ]
    for regle, nombre, exemples in stats.par_regle:
        lignes.append(f"| {regle} | {nombre} | {_cellule(' · '.join(exemples))} |")

    lignes += [
        "",
        "## Par source",
        "",
        f"⚠️ = plus de {pourcent(int(ALERTE_SOURCE * 100), 100)} des articles de la source"
        " rejetés aujourd'hui.",
        "",
        "| source | gardés | rejetés | taux de rejet |",
        "|---|---|---|---|",
    ]
    for source, gardes, rejetes in stats.par_source:
        entres = gardes + rejetes
        alerte = " ⚠️" if entres and rejetes / entres > ALERTE_SOURCE else ""
        lignes.append(f"| {source} | {gardes} | {rejetes} | {pourcent(rejetes, entres)}{alerte} |")

    regles = sorted({r for _, r in stats.croise})
    sources = [s for s, _, _ in stats.par_source]
    sources += sorted({s for s, _ in stats.croise} - set(sources))
    lignes += ["", "## Source × règle", ""]
    if regles:
        lignes.append("| source | " + " | ".join(regles) + " |")
        lignes.append("|---" * (len(regles) + 1) + "|")
        for source in sources:
            cases = [str(stats.croise.get((source, r), "·")) for r in regles]
            lignes.append(f"| {source} | " + " | ".join(cases) + " |")
    else:
        lignes.append("Aucun rejet aujourd'hui.")

    lignes += ["", "## Rejets les plus fréquents", ""]
    for rang, (regle, detail, nombre) in enumerate(stats.top_details, start=1):
        lignes.append(
            f"{rang}. {regle} · {detail} : {nombre}" if detail else f"{rang}. {regle} : {nombre}"
        )
    if not stats.top_details:
        lignes.append("Aucun rejet aujourd'hui.")

    lignes += ["", "## Contrôles", ""]
    for r in stats.controles:
        if r.ok:
            lignes.append(f"- ✅ {r.id} : {r.message}")
        else:
            lignes.append(f"- 🔴 {r.id} : {r.valeur:g} (seuil {r.seuil:g}) — {r.message}")
    return "\n".join(lignes) + "\n"


DU_JOUR = "(recupere_le AT TIME ZONE 'Europe/Paris')::date = %(jour)s"


def calculer_stats(
    conn: psycopg.Connection, passage: datetime, jour: date, controles: list[ResultatControle]
) -> StatsRapport:
    p = {"passage": passage, "jour": jour}

    def compter(sql: str) -> int:
        return conn.execute(sql, p).fetchone()[0]

    par_regle = conn.execute(
        f"""
        SELECT regle, count(*), (array_agg(titre ORDER BY recupere_le DESC))[1:2]
        FROM rejets WHERE {DU_JOUR} GROUP BY regle ORDER BY count(*) DESC, regle
        """,
        p,
    ).fetchall()
    par_source = conn.execute(
        f"""
        SELECT source, count(*) FILTER (WHERE NOT rejete), count(*) FILTER (WHERE rejete)
        FROM (SELECT source, false AS rejete FROM articles_propres WHERE {DU_JOUR}
              UNION ALL
              SELECT source, true FROM rejets WHERE {DU_JOUR}) AS du_jour
        GROUP BY source ORDER BY source
        """,
        p,
    ).fetchall()
    croise = conn.execute(
        f"SELECT source, regle, count(*) FROM rejets WHERE {DU_JOUR} GROUP BY source, regle", p
    ).fetchall()
    top = conn.execute(
        f"""
        SELECT regle,
               CASE WHEN regle = ANY(%(detail_variable)s) THEN '' ELSE coalesce(detail, '') END,
               count(*)
        FROM rejets WHERE {DU_JOUR}
        GROUP BY 1, 2 ORDER BY 3 DESC, 1, 2 LIMIT 5
        """,
        {**p, "detail_variable": list(DETAIL_VARIABLE)},
    ).fetchall()
    return StatsRapport(
        jour=jour,
        passage=passage,
        passage_gardes=compter(
            "SELECT count(*) FROM articles_propres WHERE traite_le = %(passage)s"
        ),
        passage_rejetes=compter("SELECT count(*) FROM rejets WHERE traite_le = %(passage)s"),
        jour_gardes=compter(f"SELECT count(*) FROM articles_propres WHERE {DU_JOUR}"),
        jour_rejetes=compter(f"SELECT count(*) FROM rejets WHERE {DU_JOUR}"),
        par_regle=[(r, n, list(ex)) for r, n, ex in par_regle],
        par_source=[(s, g, r) for s, g, r in par_source],
        croise={(s, r): n for s, r, n in croise},
        top_details=[(r, d, n) for r, d, n in top],
        controles=controles,
    )


def ecrire_rapport(rapports_dir: Path, jour: date, texte: str) -> Path:
    """Écrit (ou réécrit) le rapport du jour ; écriture atomique, comme pour le brut."""
    rapports_dir.mkdir(parents=True, exist_ok=True)
    chemin = rapports_dir / f"qualite-{jour.isoformat()}.md"
    tmp = chemin.with_name(chemin.name + ".tmp")
    tmp.write_text(texte, encoding="utf-8")
    os.replace(tmp, chemin)
    return chemin
