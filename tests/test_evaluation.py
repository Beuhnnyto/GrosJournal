from datetime import date
from pathlib import Path

import pytest

from gazette.evaluation import JourEvalue, Verdict, charger_evaluation, juger

CHEMIN = Path(__file__).parent.parent / "config" / "evaluation.yaml"
CONFIG = charger_evaluation(CHEMIN)
BON = {
    "part_bruit": 0.13,
    "part_plus_gros_theme": 0.10,
    "nb_themes": 40,
    "silhouette": 0.16,
    "taille_mediane": 6,
}


def test_charger_evaluation_du_depot():
    c = charger_evaluation(CHEMIN)

    assert c.recale == {
        "part_bruit_max": 0.40,
        "part_plus_gros_theme_max": 0.25,
        "nb_themes_min": 5,
        "silhouette_min": 0.0,
    }
    assert c.alerte == {
        "part_bruit_max": 0.25,
        "part_plus_gros_theme_max": 0.15,
        "silhouette_min": 0.08,
    }
    assert (c.jours_consecutifs, c.ecart_relatif_max, c.historique_jours) == (2, 0.5, 7)
    assert (c.taille_echantillon, c.bien_places_min) == (10, 6)
    assert len(c.empreinte) == 64


@pytest.mark.parametrize(
    "avant, apres, message",
    [
        ("  nb_themes_min: 5", "  nb_themes_min: 5\n  inconnu: 1", "recale.inconnu : clé inconnue"),
        ("jours_consecutifs: 2", "jours_consecutifs: deux", "derive.jours_consecutifs : entier"),
        ("  bien_places_min: 6", "", "relecture.bien_places_min : manquant"),
        ("silhouette_min: 0.08", "silhouette_min: haut", "alerte.silhouette_min : nombre"),
    ],
)
def test_charger_evaluation_erreurs(tmp_path, avant, apres, message):
    texte = CHEMIN.read_text(encoding="utf-8")
    assert avant in texte
    chemin = tmp_path / "evaluation.yaml"
    chemin.write_text(texte.replace(avant, apres, 1), encoding="utf-8")

    with pytest.raises(ValueError, match=f"evaluation.yaml : {message}"):
        charger_evaluation(chemin)


def test_section_inconnue(tmp_path):
    chemin = tmp_path / "evaluation.yaml"
    chemin.write_text(CHEMIN.read_text(encoding="utf-8") + "\nautre: {a: 1}\n", encoding="utf-8")

    with pytest.raises(ValueError, match="evaluation.yaml : autre : section inconnue"):
        charger_evaluation(chemin)


def test_reglages_du_td6(monkeypatch):
    from gazette.config import Settings

    monkeypatch.delenv("EVALUATION_PATH", raising=False)
    monkeypatch.setenv("CONFIG_DEPUIS", "")
    defaut = Settings.from_env()
    assert defaut.evaluation_path == Path("config/evaluation.yaml")
    assert defaut.config_depuis is None  # vide : le fichier monté fait foi (développement)

    monkeypatch.setenv("EVALUATION_PATH", "/app/config/evaluation.yaml")
    monkeypatch.setenv("CONFIG_DEPUIS", "github:Beuhnnyto/GrosJournal@main")
    serveur = Settings.from_env()
    assert serveur.evaluation_path == Path("/app/config/evaluation.yaml")
    assert serveur.config_depuis == "github:Beuhnnyto/GrosJournal@main"


def _jour(jour: int, alertes=(), verdict="accepte", **metriques) -> JourEvalue:
    return JourEvalue(date(2026, 11, jour), verdict, tuple(alertes), metriques)


def test_juger_accepte():
    assert juger(BON, [], CONFIG) == Verdict("accepte", (), ())


def test_juger_recale():
    v = juger({**BON, "part_bruit": 0.52, "nb_themes": 3}, [], CONFIG)

    assert v.statut == "recale"
    assert v.raisons == (
        "part_bruit 0.52 > 0.40",
        "nb_themes 3 < 5",
        "alerte : part_bruit 0.52 > 0.25",
    )
    assert v.alertes == ("part_bruit",)


def test_juger_silhouette_negative():
    v = juger({**BON, "silhouette": -0.01}, [], CONFIG)
    assert v.statut == "recale"
    assert v.raisons[0] == "silhouette -0.01 < 0.00"


def test_juger_sans_silhouette():
    # moins de 2 thèmes : pas de silhouette ; le run est recalé par nb_themes, sans planter
    mesures = {k: v for k, v in BON.items() if k != "silhouette"} | {"nb_themes": 1}
    assert juger(mesures, [], CONFIG).statut == "recale"


def test_alerte_un_jour_puis_deux():
    alerte = {**BON, "part_bruit": 0.30}

    assert juger(alerte, [], CONFIG).statut == "accepte"
    assert juger(alerte, [], CONFIG).alertes == ("part_bruit",)
    assert juger(alerte, [_jour(30, ["part_bruit"])], CONFIG).statut == "revue"
    # une autre alerte la veille : pas la même tendance
    assert juger(alerte, [_jour(30, ["silhouette"])], CONFIG).statut == "accepte"
    # la veille immédiate compte, pas un jour plus ancien
    assert juger(alerte, [_jour(30), _jour(29, ["part_bruit"])], CONFIG).statut == "accepte"


def test_ecart_a_la_mediane():
    jours = [_jour(30 - i, nb_themes=40, taille_mediane=6) for i in range(3)]

    assert "ecart_nb_themes" in juger({**BON, "nb_themes": 15}, jours, CONFIG).alertes
    # moins de 3 jours d'historique : pas de comparaison
    assert "ecart_nb_themes" not in juger({**BON, "nb_themes": 15}, jours[:2], CONFIG).alertes
    # les jours recalés ne comptent pas dans la médiane
    recales = [_jour(30 - i, verdict="recale", nb_themes=5, taille_mediane=6) for i in range(3)]
    assert "ecart_nb_themes" not in juger({**BON, "nb_themes": 15}, recales, CONFIG).alertes
