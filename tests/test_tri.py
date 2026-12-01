from datetime import UTC, datetime, timedelta
from pathlib import Path

from gazette.normalisation import normaliser_article
from gazette.regles import charger_regles
from gazette.tri import Garde, jaccard, trier

CONFIG = charger_regles(Path(__file__).parent.parent / "regles.toml")
COLLECTE = "2026-11-30T10:42:00+00:00"


def _article(source: str, titre: str, publie_le: str, lien: str | None = None):
    lien = lien or f"https://exemple.fr/{source}/{abs(hash(titre))}"
    brut = {
        "id": f"{source}|{titre}"[:60],
        "source": source,
        "lien": lien,
        "titre": titre,
        "resume": "",
        "publie_le": publie_le,
        "recupere_le": COLLECTE,
        "rubrique": None,
    }
    return normaliser_article(brut, "x.json")


def _par_source(decisions):
    return {d.article.source: d for d in decisions}


def test_jaccard():
    assert jaccard(frozenset({"a", "b"}), frozenset({"b", "c"})) == 1 / 3
    assert jaccard(frozenset(), frozenset()) == 0.0


def test_rima_hassan():
    # les vrais titres du 30/11, dans le désordre : le tri les remet dans l'ordre de publication
    lot = [
        _article(
            "La Dépêche du Midi",
            "Rima Hassan condamnée à six mois de prison avec sursis pour apologie du terrorisme",
            "2026-11-30T10:15:10+00:00",
        ),
        _article(
            "Ouest-France",
            "Rima Hassan condamnée à six mois de prison avec sursis pour apologie du terrorisme,"
            " sans peine d’inéligibilité",
            "2026-11-30T10:00:23+00:00",
        ),
        _article(
            "Le Monde",
            "Rima Hassan condamnée à six mois de prison avec sursis, sans peine d’inéligibilité,"
            " pour apologie du terrorisme",
            "2026-11-30T09:57:10+00:00",
        ),
        _article(
            "La Croix",
            "Apologie du terrorisme : Rima Hassan condamnée à six mois de prison avec sursis",
            "2026-11-30T10:12:40+00:00",
        ),
    ]

    decisions = trier(lot, CONFIG, [])
    d = _par_source(decisions)

    assert [x.article.source for x in decisions] == [
        "Le Monde",
        "Ouest-France",
        "La Croix",
        "La Dépêche du Midi",
    ]
    assert d["Le Monde"].regle is None
    assert d["Ouest-France"].regle == "R10_doublon_exact"
    assert d["Ouest-France"].doublon_de == d["Le Monde"].article.id
    assert d["Ouest-France"].detail == "même titre que Le Monde"
    # 9 mots en commun sur 11 = 0.82 < 0.85 : deux rédactions, deux titres, on garde les deux
    assert d["La Croix"].regle is None
    assert d["La Dépêche du Midi"].regle == "R10_doublon_exact"
    assert d["La Dépêche du Midi"].doublon_de == d["La Croix"].article.id


NEUF = "alpha bravo charlie delta echo foxtrot golf hotel india"


def test_r11_autres_sources():
    a = _article("Le Monde", f"{NEUF} juliett", "2026-11-30T09:00:00+00:00")
    b = _article("Sud Ouest", NEUF, "2026-11-30T09:30:00+00:00")  # 9 / 10 = 0.9

    d = _par_source(trier([a, b], CONFIG, []))

    assert d["Sud Ouest"].regle == "R11_doublon_approche"
    assert d["Sud Ouest"].detail == "Jaccard 0.90 avec Le Monde"
    assert d["Sud Ouest"].doublon_de == a.id


def test_r11_sous_le_seuil_garde():
    huit = "alpha bravo charlie delta echo foxtrot golf hotel"
    a = _article("Le Monde", f"{huit} india", "2026-11-30T09:00:00+00:00")
    b = _article("Sud Ouest", f"{huit} juliett", "2026-11-30T09:30:00+00:00")  # 8 / 10 = 0.8

    assert [x.regle for x in trier([a, b], CONFIG, [])] == [None, None]


def test_r11_meme_source():
    a = _article("La Croix", "alpha bravo charlie delta", "2026-11-30T09:00:00+00:00")
    b = _article("La Croix", "alpha bravo charlie echo", "2026-11-30T09:30:00+00:00")  # 3/5
    c = _article("La Croix", "alpha bravo foxtrot golf", "2026-11-30T09:45:00+00:00")  # 2/6

    regles = [x.regle for x in trier([a, b, c], CONFIG, [])]

    assert regles == [None, "R11_doublon_approche", None]


def test_r11_meme_source_pas_masque_par_une_autre_source():
    """Un doublon de la même source (0.6, seuil 0.6) n'est pas caché par un article d'une autre
    source plus ressemblant (0.78) mais sous son propre seuil (0.85)."""
    a = _article(
        "La Croix",
        "alpha bravo charlie delta echo foxtrot india juliett",
        "2026-11-30T08:00:00+00:00",
    )
    b = _article(
        "Le Monde", "alpha bravo charlie delta echo foxtrot golf kilo", "2026-11-30T08:30:00+00:00"
    )
    x = _article(
        "La Croix", "alpha bravo charlie delta echo foxtrot golf hotel", "2026-11-30T09:00:00+00:00"
    )
    assert jaccard(x.mots, a.mots) == 0.6 and round(jaccard(x.mots, b.mots), 2) == 0.78

    decisions = {d.article.id: d for d in trier([a, b, x], CONFIG, [])}

    assert decisions[x.id].regle == "R11_doublon_approche"
    assert decisions[x.id].doublon_de == a.id
    assert decisions[x.id].detail == "Jaccard 0.60 avec La Croix"


def test_fenetre_48h():
    a = _article("Le Monde", "Le même titre exactement", "2026-11-28T08:00:00+00:00")
    b = _article("Libération", "Le même titre exactement", "2026-11-30T09:00:00+00:00")  # +49 h

    assert [x.regle for x in trier([a, b], CONFIG, [])] == [None, None]


def test_compare_aux_gardes_recents():
    article = _article("Libération", "Le même titre exactement", "2026-11-30T09:00:00+00:00")
    deja = Garde(
        id="garde-en-base",
        source="Le Monde",
        publie_le=datetime(2026, 11, 30, 8, tzinfo=UTC),
        mots=article.mots,
    )

    [decision] = trier([article], CONFIG, [deja])

    assert (decision.regle, decision.doublon_de) == ("R10_doublon_exact", "garde-en-base")


def test_titres_sans_mots_pas_doublons():
    # « Et de la ? » : que des mots vides ; deux titres vides de sens ne sont pas des copies
    a = _article("Le Monde", "Et de la ?", "2026-11-30T09:00:00+00:00")
    b = _article("Libération", "Et de la ?", "2026-11-30T09:30:00+00:00")
    assert a.mots == frozenset()

    assert [x.regle for x in trier([a, b], CONFIG, [])] == [None, None]


def test_regle_avant_doublon():
    titre = "Météo en Bretagne : un ciel couvert"
    a = _article("Le Monde", "Bretagne ciel couvert", "2026-11-30T09:00:00+00:00")
    b = _article("Le Télégramme", titre, "2026-11-30T09:30:00+00:00")

    d = _par_source(trier([a, b], CONFIG, []))

    assert d["Le Télégramme"].regle == "R09_meteo"


def test_le_rejete_ne_sert_pas_de_reference():
    # un article rejeté par une règle n'entre pas dans les gardés : son double reste gardé
    a = _article("Le Monde", "Les vieux souvenirs", "2026-11-01T09:00:00+00:00")  # R04
    b = _article("Libération", "Les vieux souvenirs", "2026-11-30T09:00:00+00:00")

    d = _par_source(trier([a, b], CONFIG, []))

    assert d["Le Monde"].regle == "R04_perime"
    assert d["Libération"].regle is None


def test_ecart_absolu_dans_la_fenetre():
    # un gardé en base publié APRÈS l'article compte aussi (l'écart est pris en valeur absolue)
    article = _article("Libération", "Le même titre exactement", "2026-11-30T09:00:00+00:00")
    plus_recent = Garde(
        "g", "Le Monde", datetime(2026, 11, 30, 9, tzinfo=UTC) + timedelta(hours=1), article.mots
    )

    assert trier([article], CONFIG, [plus_recent])[0].regle == "R10_doublon_exact"


def test_jamais_doublon_de_lui_meme():
    # vu le 01/12 : deux passages simultanés ; le second retrouvait l'article déjà gardé par le
    # premier parmi les « gardés récents », et le rejetait comme « doublon exact » de lui-même
    article = _article("Le Monde", "Un titre déjà gardé", "2026-11-30T09:00:00+00:00")
    lui_meme = Garde(article.id, article.source, article.publie_le, article.mots)

    [decision] = trier([article], CONFIG, [lui_meme])

    assert decision.regle is None
