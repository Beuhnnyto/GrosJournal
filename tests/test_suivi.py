import csv
import io
from datetime import UTC, datetime
from pathlib import Path

from gazette.clustering import charger_config
from gazette.suivi import EXPERIENCE, affectations_csv, journaliser, parametres
from gazette.themes import Affectation, ArticleFenetre, Regroupement, Theme

CHEMIN_CONFIG = Path(__file__).parent.parent / "config" / "clustering.yaml"
CONFIG = charger_config(CHEMIN_CONFIG)
ARTICLES = [
    ArticleFenetre("a", "Le Monde", "Budget : le vote, enfin", "Budget : le vote, enfin"),
    ArticleFenetre("b", "La Croix", "Tempête en Bretagne", "Tempête en Bretagne"),
    ArticleFenetre("c", "Le Monde", "Un chat perdu", "Un chat perdu"),
]
REGROUPEMENT = Regroupement(
    themes=[
        Theme(0, "budget · vote · deputes", ("budget", "vote", "deputes"), 1),
        Theme(1, "tempete · bretagne · vent", ("tempete", "bretagne", "vent"), 1),
    ],
    affectations=[
        Affectation("a", 0, 0.9),
        Affectation("b", 1, 0.8),
        Affectation("c", None, 0.0),
    ],
    modele=None,
)
DEBUT = datetime(2026, 11, 30, 6, tzinfo=UTC)
FIN = datetime(2026, 12, 1, 6, tzinfo=UTC)


def test_parametres():
    p = parametres(CONFIG, ARTICLES, DEBUT, FIN, "h" * 64)

    assert p["nb_articles"] == 3
    assert p["source.Le Monde"] == 2
    assert p["fenetre_debut"] == "2026-11-30T06:00:00+00:00"
    assert p["modele_revision"] == "e8f8c211226b894fcb81acc59f3b34ba3efd5f42"
    assert p["config_empreinte"] == CONFIG.empreinte
    assert p["umap.n_neighbors"] == 15
    assert p["version.bertopic"].startswith("0.17")


def test_journaliser(mlflow_local, tmp_path):
    dossier_modele = tmp_path / "modele"
    dossier_modele.mkdir()
    (dossier_modele / "topics.json").write_text("{}", encoding="utf-8")
    mlflow_local.set_experiment(EXPERIENCE)

    with mlflow_local.start_run() as run:
        journaliser(
            REGROUPEMENT,
            ARTICLES,
            CONFIG,
            CHEMIN_CONFIG,
            {"nb_themes": 2, "part_bruit": 0.3333},
            DEBUT,
            FIN,
            "h" * 64,
            dossier_modele,
        )

    lu = mlflow_local.get_run(run.info.run_id)
    assert lu.info.status == "FINISHED"
    assert lu.data.params["nb_articles"] == "3"
    assert lu.data.params["umap.random_state"] == "42"
    assert "source.Le Monde" in lu.data.params
    assert lu.data.metrics["nb_themes"] == 2
    artefacts = {a.path for a in mlflow_local.MlflowClient().list_artifacts(run.info.run_id)}
    assert artefacts == {"themes.json", "affectations.csv", "clustering.yaml", "modele"}


def test_affectations_csv():
    lignes = list(csv.reader(io.StringIO(affectations_csv(REGROUPEMENT, ARTICLES))))

    assert lignes[0] == ["article_id", "source", "titre", "theme"]
    assert lignes[1] == ["a", "Le Monde", "Budget : le vote, enfin", "budget · vote · deputes"]
    assert lignes[3][-1] == "bruit"
    # la virgule du titre n'a pas cassé la colonne : le module csv a mis des guillemets
    assert '"Budget : le vote, enfin"' in affectations_csv(REGROUPEMENT, ARTICLES)
