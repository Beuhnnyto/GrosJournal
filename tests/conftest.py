from pathlib import Path

import pytest
from serveur import ServeurTest, demarrer

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def fixtures_dir() -> Path:
    return FIXTURES


@pytest.fixture
def serveur():
    """Serveur HTTP local ; régler `serveur.reponses` / `serveur.etag` dans le test."""
    s = ServeurTest()
    httpd = demarrer(s)
    yield s
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def mlflow_local(tmp_path, monkeypatch):
    """MLflow sans serveur : les runs sont écrits dans un dossier temporaire."""
    import mlflow

    # le stockage en dossier est « en maintenance » depuis MLflow 3 : on l'autorise pour les tests
    monkeypatch.setenv("MLFLOW_ALLOW_FILE_STORE", "true")
    monkeypatch.setenv("MLFLOW_DISABLE_AGENT_HINT", "1")
    mlflow.set_tracking_uri((tmp_path / "mlruns").as_uri())
    yield mlflow
    if mlflow.active_run():
        mlflow.end_run()
    mlflow.set_tracking_uri(None)
