from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from gazette.normalisation import ArticleNormalise, hote_et_chemin, mots_titre
from gazette.regles import charger_regles, premiere_regle

RACINE = Path(__file__).parent.parent
COLLECTE = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)
CONFIG = charger_regles(RACINE / "regles.toml")


def _article(**champs) -> ArticleNormalise:
    lien = champs.pop("lien", "https://www.lemonde.fr/societe/article/x")
    hote, chemin = hote_et_chemin(lien)
    titre = champs.pop("titre", "Un vrai article de société")
    article = ArticleNormalise(
        id="id",
        source="Le Monde",
        lien=lien,
        titre=titre,
        resume="",
        publie_le=COLLECTE - timedelta(hours=1),
        date_estimee=False,
        recupere_le=COLLECTE,
        rubrique=None,
        hote=hote,
        chemin=chemin,
        mots=mots_titre(titre),
        chemin_brut="x.json",
    )
    return replace(article, **champs)


def _regle(**champs) -> str | None:
    trouvee = premiere_regle(_article(**champs), CONFIG.regles)
    return trouvee[0] if trouvee else None


def test_charge_le_fichier_du_depot():
    assert [r.id for r in CONFIG.regles] == [
        "R01_titre_vide",
        "R02_encodage_casse",
        "R03_date_future",
        "R04_perime",
        "R05_publi",
        "R06_horoscope",
        "R07_programme_tv",
        "R08_jeux_concours",
        "R09_meteo",
        "R10_doublon_exact",
        "R11_doublon_approche",
    ]
    assert CONFIG.controles["taux_rejet_max"] == 0.8
    assert CONFIG.purge_jours == 90


def test_article_ordinaire_garde():
    assert _regle() is None


def test_r01_titre_vide():
    assert _regle(titre="…") == "R01_titre_vide"
    assert _regle(titre="Jeu 2") is None


def test_r02_encodage_casse():
    assert premiere_regle(_article(titre="DÃ©cision"), CONFIG.regles) == (
        "R02_encodage_casse",
        "titre : Ã©",
    )
    assert _regle(titre="Décision") is None


def test_r03_date_future():
    assert premiere_regle(_article(publie_le=COLLECTE + timedelta(minutes=90)), CONFIG.regles) == (
        "R03_date_future",
        "publié 1 h après la collecte",
    )
    assert _regle(publie_le=COLLECTE + timedelta(minutes=45)) is None


def test_r04_perime():
    # la carte des carburants de La Dépêche, ressortie dans le flux deux mois et demi plus tard
    vieux = datetime(2026, 9, 17, 4, 55, tzinfo=UTC)
    assert premiere_regle(_article(publie_le=vieux), CONFIG.regles) == (
        "R04_perime",
        "publié 74 jours avant la collecte",
    )
    assert _regle(publie_le=COLLECTE - timedelta(days=6)) is None


def test_date_estimee_jamais_perimee_ni_future():
    # pas de date dans le flux : publie_le = recupere_le, rien à reprocher
    assert _regle(publie_le=COLLECTE, date_estimee=True) is None


def test_r05_publi():
    assert _regle(titre="Publi-reportage : la Bretagne autrement") == "R05_publi"
    assert _regle(lien="https://www.lemonde.fr/partenaires/offre-x") == "R05_publi"
    # le piège : « publi » dans les paramètres de tous les liens Ouest-France
    lien = "https://www.ouest-france.fr/sport/x?utm_source=fluxpublicactu"
    assert _regle(lien=lien, titre="Un sondage publié lundi") is None


def test_r06_horoscope():
    assert _regle(rubrique="Horoscope") == "R06_horoscope"
    assert _regle(titre="Le télescope qui révolutionne l'astronomie") is None


def test_r07_programme_tv():
    lien = "https://programmetv.ouest-france.fr/feuilleton/policier/un-si-grand-soleil"
    assert premiere_regle(_article(lien=lien), CONFIG.regles) == (
        "R07_programme_tv",
        "hote : programmetv.ouest-france.fr",
    )
    assert _regle(lien="https://tvmag.lefigaro.fr/programme-tv/actu-tele/x") == "R07_programme_tv"
    assert _regle(titre="Le programme de la gauche pour 2027") is None


def test_r08_jeux_concours():
    titre = "La Dépêche du Midi lance son espace jeux : à vos neurones, prêts, jouez !"
    assert premiere_regle(_article(titre=titre), CONFIG.regles) == (
        "R08_jeux_concours",
        "titre : espace jeux",
    )
    assert _regle(titre="Sudoku du jour") == "R08_jeux_concours"
    lien = "https://www.lefigaro.fr/sports/jeux-olympiques/leon-marchand"
    assert _regle(lien=lien, titre="Léon Marchand très ambitieux") is None
    assert _regle(titre="Les jeunes et l'emploi") is None


def test_r09_meteo():
    titre = "Météo en Bretagne : un ciel couvert, quelques rafales jusqu'à 50 km/h"
    assert _regle(titre=titre) == "R09_meteo"
    lien = "https://www.sudouest.fr/environnement/meteo/grece-ferries"
    assert _regle(lien=lien, titre="Grèce : ferries à l'arrêt, coupures de courant") is None


def test_premiere_regle_gagne():
    vieil_horoscope = _article(rubrique="Horoscope", publie_le=datetime(2025, 2, 1, tzinfo=UTC))
    assert premiere_regle(vieil_horoscope, CONFIG.regles)[0] == "R04_perime"


def _toml(tmp_path, texte: str) -> Path:
    chemin = tmp_path / "regles.toml"
    chemin.write_text("[controles]\n[purge]\njours = 90\n" + texte, encoding="utf-8")
    return chemin


def test_refuse_id_en_double(tmp_path):
    texte = '[[regle]]\nid = "R09_meteo"\nsorte = "motif"\nchamps = ["titre"]\nmotif = "a"\n' * 2
    with pytest.raises(ValueError, match="R09_meteo : id en double"):
        charger_regles(_toml(tmp_path, texte))


def test_refuse_regex_invalide(tmp_path):
    texte = '[[regle]]\nid = "R05_publi"\nsorte = "motif"\nchamps = ["titre"]\nmotif = "(publi"\n'
    with pytest.raises(ValueError, match="R05_publi : motif invalide"):
        charger_regles(_toml(tmp_path, texte))


def test_refuse_champ_inconnu(tmp_path):
    texte = '[[regle]]\nid = "R05_publi"\nsorte = "motif"\nchamps = ["auteur"]\nmotif = "a"\n'
    with pytest.raises(ValueError, match="R05_publi : champ inconnu"):
        charger_regles(_toml(tmp_path, texte))


def test_refuse_doublon_avant_motif(tmp_path):
    texte = (
        '[[regle]]\nid = "R10_doublon_exact"\nsorte = "integree"\nfenetre_heures = 48\n'
        '[[regle]]\nid = "R09_meteo"\nsorte = "motif"\nchamps = ["titre"]\nmotif = "a"\n'
    )
    with pytest.raises(ValueError, match="R09_meteo : .*après les règles de doublon"):
        charger_regles(_toml(tmp_path, texte))


def test_chaque_regle_est_documentee():
    doc = (RACINE / "docs" / "qualite.md").read_text(encoding="utf-8")
    absentes = [r.id for r in CONFIG.regles if r.id not in doc]
    assert absentes == []
