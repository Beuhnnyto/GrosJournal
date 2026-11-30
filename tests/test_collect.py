from dataclasses import replace
from datetime import UTC, datetime, timedelta

from gazette.collect import (
    SEUIL_SOMMEIL,
    Bilan,
    EtatSource,
    apres_passage,
    collecter,
    ligne_journal,
    ligne_totaux,
)
from gazette.sources import Source

T0 = datetime(2026, 11, 30, 6, 0, tzinfo=UTC)


def _etat(url: str, **kwargs) -> EtatSource:
    return EtatSource(source=Source("Ouest-France", "PQR", "Bretagne", url), **kwargs)


def _collecter(etat, data_dir, maintenant=T0):
    return collecter(
        etat,
        data_dir=data_dir,
        user_agent="test",
        timeout=5,
        maintenant=maintenant,
        attentes=(0.01, 0.01),
    )


def _nb_fichiers(data_dir):
    return len(list((data_dir / "articles_bruts").rglob("*.json")))


def test_source_en_panne(serveur, tmp_path):
    """Le serveur renvoie 503 en boucle : 3 passages ratés, puis la source dort."""
    serveur.reponses = [(503, b"", {})]
    etat = _etat(serveur.url)

    for passage in range(1, SEUIL_SOMMEIL + 1):
        maintenant = T0 + timedelta(minutes=30 * passage)
        bilan = _collecter(etat, tmp_path, maintenant)
        assert bilan.statut == "echec"
        assert "503" in bilan.erreur
        etat = apres_passage(etat, bilan, maintenant)
        assert etat.echecs_consecutifs == passage

    assert etat.en_sommeil
    assert len(serveur.requetes) == 3 * SEUIL_SOMMEIL  # 3 essais (backoff) par passage

    # 4e passage : la source dort, on ne la sollicite plus du tout
    bilan = _collecter(etat, tmp_path)
    assert bilan.statut == "sommeil"
    assert len(serveur.requetes) == 3 * SEUIL_SOMMEIL
    assert apres_passage(etat, bilan, T0) == etat


def test_404_une_seule_requete(serveur, tmp_path):
    serveur.reponses = [(404, b"", {})]
    etat = _etat(serveur.url)

    bilan = _collecter(etat, tmp_path)

    assert bilan.statut == "echec"
    assert len(serveur.requetes) == 1
    assert apres_passage(etat, bilan, T0).echecs_consecutifs == 1


def test_deux_passages_zero_doublon(serveur, tmp_path, fixtures_dir):
    # Ouest-France n'envoie pas d'ETag : c'est bien la déduplication par fichier qu'on teste
    serveur.reponses = [(200, (fixtures_dir / "ouest-france-une.xml").read_bytes(), {})]
    etat = _etat(serveur.url)

    premier = _collecter(etat, tmp_path)
    etat = apres_passage(etat, premier, T0)
    second = _collecter(etat, tmp_path, T0 + timedelta(minutes=30))

    assert (premier.statut, premier.recus, premier.ecrits, premier.ignores) == ("ok", 10, 10, 0)
    assert (second.statut, second.recus, second.ecrits, second.ignores) == ("ok", 10, 0, 10)
    assert _nb_fichiers(tmp_path) == 10


def test_304_au_second_passage(serveur, tmp_path, fixtures_dir):
    serveur.reponses = [(200, (fixtures_dir / "le-monde-une.xml").read_bytes(), {})]
    serveur.etag = '"v1"'
    etat = _etat(serveur.url)

    premier = _collecter(etat, tmp_path)
    etat = apres_passage(etat, premier, T0)
    assert etat.etag == '"v1"'
    second = _collecter(etat, tmp_path)

    assert second.statut == "inchange"
    assert (second.recus, second.ecrits) == (0, 0)
    assert serveur.requetes[1]["If-None-Match"] == '"v1"'
    assert _nb_fichiers(tmp_path) == 16


def test_reussite_remet_compteur_a_zero(serveur, tmp_path, fixtures_dir):
    serveur.reponses = [(200, (fixtures_dir / "le-monde-une.xml").read_bytes(), {})]
    etat = _etat(serveur.url, echecs_consecutifs=2, derniere_erreur="503 Service Unavailable")

    etat = apres_passage(etat, _collecter(etat, tmp_path), T0)

    assert etat.echecs_consecutifs == 0
    assert etat.derniere_reussite == T0
    assert etat.derniere_erreur is None


def test_page_html_anti_bot(serveur, tmp_path):
    # certains éditeurs renvoient une page HTML avec un code 200 au lieu du flux
    serveur.reponses = [(200, b"<html>Access Denied</html", {"Content-Type": "text/html"})]

    bilan = _collecter(_etat(serveur.url), tmp_path)

    assert bilan.statut == "echec"
    assert "Flux illisible" in bilan.erreur
    assert len(serveur.requetes) == 1  # flux cassé = erreur permanente, pas de reprise


def test_ligne_journal_formats():
    etat = EtatSource(source=Source("Le Monde", "PQN", "National", "u"))

    ok = Bilan("ok", recus=30, ecrits=4, ignores=26, duree=0.421)
    assert ligne_journal(etat, ok) == "Le Monde | ok | reçus=30 écrits=4 ignorés=26 | 0.42 s"

    inchange = Bilan("inchange", duree=0.1)
    assert ligne_journal(etat, inchange) == (
        "Le Monde | inchangé (304) | reçus=0 écrits=0 ignorés=0 | 0.10 s"
    )

    echec = Bilan("echec", duree=6.02, erreur="503 Service Unavailable (après 3 essais)")
    apres = replace(etat, echecs_consecutifs=2)  # l'état *après* le passage
    assert ligne_journal(apres, echec) == (
        "Le Monde | ÉCHEC 2/3 : 503 Service Unavailable (après 3 essais) | 6.02 s"
    )

    dort = replace(etat, echecs_consecutifs=3, derniere_erreur="404 Not Found")
    assert ligne_journal(dort, Bilan("sommeil")) == (
        "Le Monde | EN SOMMEIL (3 échecs) : 404 Not Found "
        '| réveiller : gazette reveiller "Le Monde"'
    )


def test_ligne_totaux():
    bilans = [
        Bilan("ok", recus=30, ecrits=4, ignores=26),
        Bilan("inchange"),
        Bilan("echec", erreur="503"),
        Bilan("sommeil"),
    ]
    assert ligne_totaux(bilans) == (
        "Total : 4 sources, 2 ok, 1 échec, 1 en sommeil | reçus=30 écrits=4 ignorés=26"
    )


def test_erreur_inattendue_ne_casse_pas(serveur, tmp_path, monkeypatch):
    # un bug imprévu sur un flux ne doit pas faire planter le passage des autres sources
    def plante(*args, **kwargs):
        raise KeyError("champ inattendu")

    monkeypatch.setattr("gazette.collect.parse_feed", plante)
    serveur.reponses = [(200, b"<rss/>", {})]

    bilan = _collecter(_etat(serveur.url), tmp_path)

    assert bilan.statut == "echec"
    assert "KeyError" in bilan.erreur
