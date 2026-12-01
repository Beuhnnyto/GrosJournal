from datetime import UTC, date, datetime

from gazette.controles import ResultatControle
from gazette.rapport import StatsRapport, construire_rapport, ecrire_rapport, jour_paris, pourcent

PASSAGE = datetime(2026, 11, 30, 9, 30, tzinfo=UTC)
STATS = StatsRapport(
    jour=date(2026, 11, 30),
    passage=PASSAGE,
    passage_gardes=7,
    passage_rejetes=3,
    jour_gardes=40,
    jour_rejetes=50,
    par_regle=[
        (
            "R07_programme_tv",
            14,
            ["« Un si grand soleil » : les résumés en avance", "« Canon français » : Pascal Praud"],
        ),
        ("R10_doublon_exact", 2, ["Rima Hassan condamnée à six mois"]),
    ],
    par_source=[("Ouest-France", 4, 46), ("Le Monde", 36, 4)],
    croise={("Ouest-France", "R07_programme_tv"): 14, ("Le Monde", "R10_doublon_exact"): 2},
    top_details=[("R07_programme_tv", "hote : programmetv.ouest-france.fr", 14)],
    controles=[
        ResultatControle("C01_aucune_date_future", True, 0, 0, "aucun : article(s) futurs"),
        ResultatControle("C03_taux_rejet_source", False, 0.92, 0.8, "Ouest-France 92 % (46/50)"),
    ],
)


def test_pourcent():
    assert pourcent(46, 50) == "92 %"
    assert pourcent(0, 0) == "—"


def test_rapport_titre_et_sections():
    texte = construire_rapport(STATS)

    assert texte.startswith("# Rapport de qualité — 30/11/2026")
    sections = [
        "## Dernier passage",
        "## Cumul du jour",
        "## Par règle",
        "## Par source",
        "## Source × règle",
        "## Rejets les plus fréquents",
        "## Contrôles",
    ]
    positions = [texte.index(s) for s in sections]
    assert positions == sorted(positions)


def test_rapport_cumuls():
    texte = construire_rapport(STATS)
    assert "10 entrés, 7 gardés, 3 rejetés (30 %)" in texte
    assert "90 entrés, 40 gardés, 50 rejetés (56 %)" in texte


def test_rapport_par_source():
    texte = construire_rapport(STATS)
    assert "| Ouest-France | 4 | 46 | 92 % ⚠️ |" in texte
    assert "| Le Monde | 36 | 4 | 10 % |" in texte  # ⚠️ seulement au-delà de 50 %


def test_rapport_par_regle_avec_exemples():
    ligne = next(x for x in construire_rapport(STATS).splitlines() if "| R07_programme_tv |" in x)
    assert "| 14 |" in ligne
    assert "Un si grand soleil" in ligne and "Canon français" in ligne


def test_rapport_croise():
    texte = construire_rapport(STATS)
    assert "| source | R07_programme_tv | R10_doublon_exact |" in texte
    assert "| Ouest-France | 14 | · |" in texte


def test_rapport_top():
    texte = construire_rapport(STATS)
    assert "R07_programme_tv · hote : programmetv.ouest-france.fr : 14" in texte


def test_rapport_controles():
    texte = construire_rapport(STATS)
    assert "🔴 C03_taux_rejet_source : 0.92 (seuil 0.8) — Ouest-France 92 % (46/50)" in texte
    assert "✅ C01_aucune_date_future" in texte


def test_rapport_jour_vide():
    vide = StatsRapport(date(2026, 11, 30), PASSAGE, 0, 0, 0, 0, [], [], {}, [], [])

    texte = construire_rapport(vide)

    assert "0 entrés, 0 gardés, 0 rejetés (—)" in texte


def test_les_barres_verticales_ne_cassent_pas_les_tableaux():
    # un titre qui contient « | » couperait une ligne de tableau markdown en deux
    stats = StatsRapport(
        date(2026, 11, 30),
        PASSAGE,
        0,
        1,
        0,
        1,
        [("R09_meteo", 1, ["Météo | Bretagne"])],
        [],
        {},
        [],
        [],
    )
    assert "Météo \\| Bretagne" in construire_rapport(stats)


def test_jour_paris():
    # 23 h 30 UTC le 30/11 = 0 h 30 le 1er décembre à Paris
    assert jour_paris(datetime(2026, 11, 30, 23, 30, tzinfo=UTC)) == date(2026, 12, 1)


def test_ecrire_rapport(tmp_path):
    dossier = tmp_path / "rapports"

    ecrire_rapport(dossier, date(2026, 11, 30), "premier")
    chemin = ecrire_rapport(dossier, date(2026, 11, 30), "second")

    assert chemin == dossier / "qualite-2026-11-30.md"
    assert chemin.read_text(encoding="utf-8") == "second"
    assert list(dossier.glob("*.tmp")) == []


def test_rapport_top_sans_detail():
    # R04, R10… : le détail change à chaque article, le rapport les regroupe par règle seule
    stats = StatsRapport(
        date(2026, 11, 30), PASSAGE, 0, 3, 0, 3, [], [], {}, [("R04_perime", "", 3)], []
    )
    assert "1. R04_perime : 3" in construire_rapport(stats)
