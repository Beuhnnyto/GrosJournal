import json
from dataclasses import replace
from datetime import UTC, datetime

from gazette.collect import Bilan, EtatSource
from gazette.journal import ecrire_evenement, evenement_passage, evenement_source
from gazette.sources import Source

T = datetime(2026, 11, 30, 9, 30, 0, tzinfo=UTC)
LE_MONDE = EtatSource(source=Source("Le Monde", "PQN", "National", "u"))


def test_evenement_source_ok():
    bilan = Bilan("ok", recus=16, ecrits=4, ignores=12, duree=0.2456)

    assert evenement_source(LE_MONDE, bilan, T) == {
        "horodatage": "2026-11-30T09:30:00+00:00",
        "evenement": "source_collectee",
        "source": "Le Monde",
        "statut": "ok",
        "recus": 16,
        "ecrits": 4,
        "ignores": 12,
        "duree_s": 0.246,
        "echecs_consecutifs": 0,
        "erreur": None,
    }


def test_evenement_source_echec():
    apres = replace(LE_MONDE, echecs_consecutifs=2)  # l'état *après* le passage
    bilan = Bilan("echec", duree=6.0, erreur="503 Service Unavailable (après 3 essais)")

    evenement = evenement_source(apres, bilan, T)

    assert evenement["statut"] == "echec"
    assert evenement["echecs_consecutifs"] == 2
    assert evenement["erreur"] == "503 Service Unavailable (après 3 essais)"


def test_evenement_source_sommeil_reprend_la_derniere_erreur():
    dort = replace(LE_MONDE, echecs_consecutifs=3, derniere_erreur="404 Not Found")

    evenement = evenement_source(dort, Bilan("sommeil"), T)

    assert (evenement["statut"], evenement["erreur"]) == ("sommeil", "404 Not Found")


def test_evenement_passage():
    bilans = [Bilan("ok", recus=30, ecrits=4, ignores=26), Bilan("inchange"), Bilan("echec")]

    assert evenement_passage(bilans, T, duree=7.04) == {
        "horodatage": "2026-11-30T09:30:00+00:00",
        "evenement": "passage_termine",
        "sources": 3,
        "ok": 1,
        "inchange": 1,
        "echec": 1,
        "sommeil": 0,
        "recus": 30,
        "ecrits": 4,
        "ignores": 26,
        "duree_s": 7.04,
    }


def test_ecrire_evenement_une_ligne_json_par_evenement(tmp_path):
    ecrire_evenement(tmp_path, {"horodatage": T.isoformat(), "evenement": "a", "source": "Été"})
    chemin = ecrire_evenement(tmp_path, {"horodatage": T.isoformat(), "evenement": "b"})

    # un fichier par jour (UTC), au format JSON Lines : une ligne = un objet JSON
    assert chemin == tmp_path / "journal" / "collecte-2026-11-30.jsonl"
    lignes = chemin.read_text(encoding="utf-8").splitlines()
    assert [json.loads(ligne)["evenement"] for ligne in lignes] == ["a", "b"]
    assert "Été" in lignes[0]  # accents lisibles, pas É
