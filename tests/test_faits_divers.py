"""Faits divers : repérage et lieu. Les cas viennent des vrais articles du 01/12/2026."""

from pathlib import Path

import pytest

from gazette.faits_divers import (
    ArticleAClasser,
    Commune,
    Geographie,
    arbre_faits_divers,
    charger_regles_fd,
    classer,
    dessiner_arbre,
    segments,
    slug,
)

CONFIG = Path(__file__).parent.parent / "config"
REGLES = charger_regles_fd(CONFIG / "faits_divers.yaml")


def _commune(nom, insee, dep, cp, pop):
    return Commune(nom, insee, dep, (cp,), pop)


# une petite France : de quoi tester homonymes, départements et pièges
GEO = Geographie(
    [
        _commune("Toulouse", "31555", "31", "31000", 514819),
        _commune("Vannes", "56260", "56", "56000", 55790),
        _commune("Bordeaux", "33063", "33", "33000", 261804),
        _commune("Paris", "75056", "75", "75001", 2103778),
        _commune("Béziers", "34032", "34", "34500", 80000),
        _commune("Vienne", "38544", "38", "38200", 30000),
        _commune("Lésigny", "86128", "86", "86270", 500),
        _commune("Lésigny", "77249", "77", "77150", 7500),
        _commune("Le Mans", "72181", "72", "72000", 145000),
        _commune("Saint-Brieuc", "22278", "22", "22000", 44000),
        _commune("Matignon", "22143", "22", "22550", 1771),
    ],
    {"31": "Haute-Garonne", "81": "Tarn", "86": "Vienne", "29": "Finistère", "22": "Côtes-d'Armor"},
    ignores=REGLES.ignores,
)


def _article(titre, extrait="", lien="https://exemple.fr/x", rubrique=None):
    return ArticleAClasser("id", titre, extrait, lien, rubrique)


def _lieu(titre, extrait="", lien="https://exemple.fr/x", **kw):
    lieu = GEO.lieu(titre, extrait, lien, REGLES.juridictions, **kw)
    if lieu is None:
        return None
    return (lieu.commune.nom if lieu.commune else None, lieu.departement)


def test_slug_et_segments():
    assert slug("Saint-Brieuc") == "saint-brieuc"
    assert slug("Côtes-d'Armor") == "cotes-d-armor"
    lien = "https://www.ouest-france.fr/societe/faits-divers/un-pieton-f2cd?utm_source=x"
    assert segments(lien) == ["societe", "faits-divers", "un-pieton-f2cd"]


@pytest.mark.parametrize(
    "titre, extrait, attendu",
    [
        ("Un TER à l'arrêt près de Vannes pendant trois heures", "", ("Vannes", "56")),
        ("Le domicile d'une élue criblé de balles près de Toulouse", "", ("Toulouse", "31")),
        ("Violente collision dans le Tarn : trois blessés", "", (None, "81")),
        ("Un piéton de 14 ans percuté dans le Finistère", "", (None, "29")),
        ("Saint-Brieuc : un incendie dans un immeuble", "", ("Saint-Brieuc", "22")),
        ("Un accident au Mans", "", ("Le Mans", "72")),
        # l’apostrophe typographique ne gêne pas
        ("Un vol à l’arraché à Bordeaux", "", ("Bordeaux", "33")),
        # « (Vienne) » est le département : la commune homonyme de l'Isère n'est pas retenue,
        # et l'homonyme de la Vienne l'emporte sur le plus peuplé (Seine-et-Marne)
        ("Un faux médecin", "L'ancien maire de Lésigny (Vienne) condamné", ("Lésigny", "86")),
        # pas de lieu : « à Matignon » (commune des Côtes-d'Armor ignorée), Kiev (pas en France)
        ("Le Premier ministre reçu à Matignon", "", None),
        ("Kiev : une attaque fait cinq morts", "", None),
    ],
)
def test_lieu(titre, extrait, attendu):
    assert _lieu(titre, extrait) == attendu


def test_lieu_par_le_lien_le_telegramme():
    lien = "https://www.letelegramme.fr/morbihan/vannes-56000/le-plafonnier-7170431.php"
    assert _lieu("Un TER à l'arrêt", lien=lien) == ("Vannes", "56")


def test_lieu_du_proces_ignore():
    assert _lieu("Il sera jugé à Paris en mars") is None
    assert _lieu("Un instituteur jugé pour des viols commis à Bordeaux") == ("Bordeaux", "33")


def test_role_ignore_si_demande():
    titre = "Robert Ménard, maire de Béziers, condamné à une amende"
    assert _lieu(titre) == ("Béziers", "34")
    assert _lieu(titre, roles=False) is None


def test_etiquette_rubrique_ou_chemin():
    par_rubrique = classer(_article("Un drame", rubrique="Faits divers"), REGLES, GEO)
    assert par_rubrique.signal == "rubrique:Faits divers"
    assert par_rubrique.lieu is None  # fait divers même sans lieu

    lien = "https://www.ouest-france.fr/societe/faits-divers/un-cycliste-inanime-a-angers"
    assert classer(_article("Un cycliste", lien=lien), REGLES, GEO).signal == "chemin:faits-divers"


def test_justice_avec_seulement_le_departement():
    lien = "https://www.liberation.fr/societe/police-justice/cavale-20261201/"
    article = _article("Un pédocriminel en cavale arrêté dans le Tarn", lien=lien)
    assert classer(article, REGLES, GEO).signal == "justice+lieu"


def test_justice_seulement_avec_le_lieu_des_faits():
    lien = "https://www.liberation.fr/societe/police-justice/proces-20261201/"
    local = _article(
        "Procès d'un instituteur accusé de viols à l'école Saint-Genès à Bordeaux", lien=lien
    )
    national = _article("Sarkozy : la cour d'appel confirme la condamnation", lien=lien)
    role = _article("Robert Ménard, maire de Béziers, condamné", rubrique="Justice")

    assert classer(local, REGLES, GEO).signal == "justice+lieu"
    assert classer(national, REGLES, GEO) is None
    assert classer(role, REGLES, GEO) is None  # affaire nationale : reste dans les thèmes


def test_mot_cle_seulement_avec_un_lieu_en_france():
    assert classer(_article("Une collision fait trois blessés à Toulouse"), REGLES, GEO).signal == (
        "mot:collision"
    )
    assert classer(_article("Kiev : une collision entre deux trains"), REGLES, GEO) is None
    # des expressions précises : « accident industriel » n'est pas un accident de la route
    assert classer(_article("Exercice d'accident industriel à Toulouse"), REGLES, GEO) is None


def test_fichiers_officiels_charges():
    geo = Geographie.depuis_fichiers(CONFIG, REGLES.ignores)

    assert [c.code_insee for c in geo.par_nom["Toulouse"]] == ["31555"]
    assert "Matignon" not in geo.par_nom  # ignorée (homonyme de l'hôtel de Matignon)
    assert geo.departements["2A"] == "Corse-du-Sud"
    assert len(geo.departements) == 101


def _fd(i, titre, commune=None, insee=None, dep=None):
    return {"id": i, "titre": titre, "commune": commune, "code_insee": insee, "departement": dep}


FAITS = [
    _fd("a", "Cambriolage près de Toulouse", "Toulouse", "31555", "31"),
    _fd("b", "Une élue visée par des tirs", "Toulouse", "31555", "31"),
    _fd("c", "Un motard blessé en Haute-Garonne", None, None, "31"),
    _fd("d", "Collision à Albi", "Albi", "81004", "81"),
    _fd("e", "Disparition d'une fillette"),
]


DEPS = {"31": "Haute-Garonne", "81": "Tarn"}


def test_arbre_faits_divers():
    themes, affectations = arbre_faits_divers(FAITS, DEPS, min_articles=3)
    par_nom = {t.nom: t for t in themes}

    racine = par_nom["faits divers"]
    assert (racine.type, racine.parent, racine.taille) == ("faits_divers", None, 5)
    hg = par_nom["Haute-Garonne (31)"]  # 3 faits divers : son propre nœud, communes comprises
    assert (hg.type, hg.parent, hg.departement, hg.taille) == (
        "departement",
        racine.numero,
        "31",
        3,
    )
    autres = par_nom["autres lieux"]  # le Tarn (1 seul) et le fait divers sans lieu
    assert (autres.type, autres.parent, autres.taille) == ("autres", racine.numero, 2)
    assert "Tarn (81)" not in par_nom and "Toulouse" not in par_nom  # ni petit nœud, ni commune
    noeud = {a.article_id: a.numero for a in affectations}
    assert noeud == {
        "a": hg.numero,
        "b": hg.numero,
        "c": hg.numero,
        "d": autres.numero,
        "e": autres.numero,
    }
    # parents avant enfants, numéros au-dessus de ceux de BERTopic
    vus = set()
    for t in themes:
        assert t.parent is None or t.parent in vus
        assert t.numero >= 1000
        vus.add(t.numero)


def test_arbre_minimum_reglable():
    themes, _ = arbre_faits_divers(FAITS, DEPS, min_articles=1)
    assert [t.nom for t in themes] == [
        "faits divers",
        "Haute-Garonne (31)",
        "Tarn (81)",
        "autres lieux",
    ]
    assert REGLES.min_articles_noeud == 3  # la valeur de config/faits_divers.yaml


def test_arbre_reproductible_et_vide():
    assert arbre_faits_divers(FAITS, DEPS, 3) == arbre_faits_divers(FAITS[::-1], DEPS, 3)
    assert arbre_faits_divers([], DEPS, 3) == ([], [])


def test_dessiner_arbre():
    themes, _ = arbre_faits_divers(FAITS, DEPS, min_articles=3)
    lignes = dessiner_arbre([(t.numero, t.parent, t.nom, t.taille) for t in themes])

    assert lignes == [
        "faits divers — 5",
        "├─ Haute-Garonne (31) — 3",
        "└─ autres lieux — 2",
    ]
