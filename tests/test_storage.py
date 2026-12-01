import json
import os
from datetime import UTC, date, datetime, timedelta

from gazette.parse import article_id
from gazette.sources import Source
from gazette.storage import (
    chemin_article,
    ecrire_article,
    ids_bruts,
    nettoyer_payloads,
    purger_bruts,
    purger_journal,
)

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


def test_nettoyer_payloads(tmp_path):
    # un fichier écrit avant qu'on interdise les images et les crédits photo
    ancien = {**_article(), "payload": {"title": "Été", "media_credit": [{"content": "J. P."}]}}
    propre = {**_article("https://exemple.fr/b"), "payload": {"title": "Ok"}}
    ecrire_article(tmp_path, LE_MONDE, ancien)
    ecrire_article(tmp_path, LE_MONDE, propre)
    chemin_propre = chemin_article(tmp_path, LE_MONDE, propre["id"])
    date_propre = chemin_propre.stat().st_mtime_ns

    assert nettoyer_payloads(tmp_path) == 1  # seul le fichier concerné est réécrit

    relu = json.loads(chemin_article(tmp_path, LE_MONDE, ancien["id"]).read_text(encoding="utf-8"))
    assert relu == {**ancien, "payload": {"title": "Été"}}
    assert chemin_propre.stat().st_mtime_ns == date_propre
    assert nettoyer_payloads(tmp_path) == 0  # relancer ne change plus rien


def test_ids_bruts(tmp_path):
    a, b = _article(), _article("https://exemple.fr/b")
    ecrire_article(tmp_path, LE_MONDE, a)
    ecrire_article(tmp_path, LE_MONDE, b)
    tmp = chemin_article(tmp_path, LE_MONDE, "orphelin")
    tmp.with_name(tmp.name + ".tmp").write_text("{", encoding="utf-8")

    assert ids_bruts(tmp_path) == {
        a["id"]: chemin_article(tmp_path, LE_MONDE, a["id"]),
        b["id"]: chemin_article(tmp_path, LE_MONDE, b["id"]),
    }


def test_purger_bruts(tmp_path):
    vieux, recent = _article(), _article("https://exemple.fr/b")
    ecrire_article(tmp_path, LE_MONDE, vieux)
    ecrire_article(tmp_path, LE_MONDE, recent)
    limite = datetime(2026, 9, 1, tzinfo=UTC)
    il_y_a_longtemps = (limite - timedelta(days=1)).timestamp()
    os.utime(chemin_article(tmp_path, LE_MONDE, vieux["id"]), (il_y_a_longtemps,) * 2)

    assert purger_bruts(tmp_path, limite) == 1
    assert list(ids_bruts(tmp_path)) == [recent["id"]]


def test_purger_journal(tmp_path):
    journal = tmp_path / "journal"
    journal.mkdir()
    for jour in ["2026-08-31", "2026-09-01", "2026-11-30"]:
        (journal / f"collecte-{jour}.jsonl").write_text("{}\n", encoding="utf-8")

    assert purger_journal(tmp_path, date(2026, 9, 1)) == 1
    assert sorted(p.name for p in journal.iterdir()) == [
        "collecte-2026-09-01.jsonl",
        "collecte-2026-11-30.jsonl",
    ]
