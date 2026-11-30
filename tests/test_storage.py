import json

from gazette.parse import article_id
from gazette.sources import Source
from gazette.storage import chemin_article, ecrire_article

LE_MONDE = Source("Le Monde", "PQN", "National", "u")


def _article(lien="https://exemple.fr/a", titre="Été"):
    return {"id": article_id("Le Monde", lien), "source": "Le Monde", "lien": lien, "titre": titre}


def test_chemin(tmp_path):
    article = _article()
    assert chemin_article(tmp_path, LE_MONDE, article["id"]) == (
        tmp_path / "articles_bruts" / "le-monde" / f"{article['id']}.json"
    )


def test_ecrit_puis_ignore(tmp_path):
    article = _article()

    assert ecrire_article(tmp_path, LE_MONDE, article) is True
    # même clé (source, lien), titre modifié entre-temps : le premier fichier reste tel quel
    assert ecrire_article(tmp_path, LE_MONDE, {**article, "titre": "Autre"}) is False

    path = chemin_article(tmp_path, LE_MONDE, article["id"])
    assert json.loads(path.read_text(encoding="utf-8")) == article
    assert len(list((tmp_path / "articles_bruts").rglob("*.json"))) == 1


def test_tmp_orphelin_ne_bloque_pas(tmp_path):
    # un plantage pendant une écriture précédente a laissé un fichier temporaire tronqué
    article = _article()
    path = chemin_article(tmp_path, LE_MONDE, article["id"])
    path.parent.mkdir(parents=True)
    path.with_name(path.name + ".tmp").write_text('{"tronq', encoding="utf-8")

    assert ecrire_article(tmp_path, LE_MONDE, article) is True
    assert json.loads(path.read_text(encoding="utf-8")) == article
    assert list(path.parent.glob("*.tmp")) == []
