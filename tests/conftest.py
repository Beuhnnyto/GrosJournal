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
