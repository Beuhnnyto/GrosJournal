import os
from pathlib import Path
from urllib.parse import urlparse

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


def garde_base_de_test(url: str) -> None:
    """Refuse toute base dont le nom ne finit pas par _test : la fixture `pg` efface tout."""
    nom = urlparse(url).path.lstrip("/")
    if not nom.endswith("_test"):
        pytest.fail(f"refus : {nom!r} n'est pas une base de test (le nom doit finir par _test)")


@pytest.fixture
def pg():
    """Un vrai PostgreSQL, vide et migré, pour les tests du SQL (TD 6).

    TEST_DATABASE_URL absente : test ignoré (la CI la fournit avec un service postgres).
    """
    import psycopg

    from gazette.db import migrer

    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL absente : pas de PostgreSQL de test")
    garde_base_de_test(url)
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE")
        conn.execute("CREATE SCHEMA public")
    migrer(url)
    with psycopg.connect(url) as conn:
        yield conn
