import socket

import pytest

from gazette.fetch import ErreurPermanente, ErreurTransitoire, Reponse, telecharger

UA = "GrosJournal-test/1.0"


def _get(url, **kwargs):
    kwargs.setdefault("attentes", (0.01, 0.01))
    return telecharger(url, user_agent=UA, timeout=5, **kwargs)


def test_200_renvoie_contenu_et_validateurs(serveur):
    serveur.reponses = [(200, b"<rss/>", {"Last-Modified": "Mon, 30 Nov 2026 06:00:00 GMT"})]
    serveur.etag = '"v1"'

    assert _get(serveur.url) == Reponse(
        statut=200,
        contenu=b"<rss/>",
        etag='"v1"',
        last_modified="Mon, 30 Nov 2026 06:00:00 GMT",
    )


def test_envoie_user_agent_et_conditionnels(serveur):
    _get(serveur.url, etag='"v1"', last_modified="Mon, 30 Nov 2026 06:00:00 GMT")

    entetes = serveur.requetes[0]
    assert entetes["User-Agent"] == UA
    assert entetes["If-None-Match"] == '"v1"'
    assert entetes["If-Modified-Since"] == "Mon, 30 Nov 2026 06:00:00 GMT"


def test_pas_de_conditionnels_au_premier_passage(serveur):
    _get(serveur.url)
    assert "If-None-Match" not in serveur.requetes[0]
    assert "If-Modified-Since" not in serveur.requetes[0]


def test_304(serveur):
    serveur.etag = '"v1"'
    reponse = _get(serveur.url, etag='"v1"', last_modified="Mon, 30 Nov 2026 06:00:00 GMT")

    assert reponse.statut == 304
    assert reponse.contenu == b""
    # les validateurs sont conservés pour le passage suivant
    assert reponse.etag == '"v1"'
    assert reponse.last_modified == "Mon, 30 Nov 2026 06:00:00 GMT"


def test_503_reessaie_puis_echoue(serveur):
    serveur.reponses = [(503, b"", {})]
    attentes_vues = []

    with pytest.raises(ErreurTransitoire, match="503"):
        _get(serveur.url, attentes=(2.0, 4.0), dormir=attentes_vues.append)

    assert len(serveur.requetes) == 3  # 1 essai + 2 reprises
    assert attentes_vues == [2.0, 4.0]  # le backoff : attente croissante


def test_503_puis_200_reussit(serveur):
    serveur.reponses = [(503, b"", {}), (200, b"<rss/>", {})]

    assert _get(serveur.url).contenu == b"<rss/>"
    assert len(serveur.requetes) == 2


def test_404_sans_reessai(serveur):
    serveur.reponses = [(404, b"", {})]

    with pytest.raises(ErreurPermanente, match="404"):
        _get(serveur.url)
    assert len(serveur.requetes) == 1


def test_429_est_transitoire(serveur):
    serveur.reponses = [(429, b"", {})]
    with pytest.raises(ErreurTransitoire, match="429"):
        _get(serveur.url)
    assert len(serveur.requetes) == 3


def test_port_ferme_transitoire():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    # plus personne n'écoute sur ce port : connexion refusée
    with pytest.raises(ErreurTransitoire):
        _get(f"http://127.0.0.1:{port}/flux.xml")
