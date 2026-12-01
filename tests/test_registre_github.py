"""Lecture de config/clustering.yaml sur la branche main de GitHub (serveur HTTP local)."""

import json

import httpx
import pytest

from gazette.registre import ConfigDistante, RegistreErreur, lire_main

YAML = b"planification: {heure: 7}\n"
COMMIT = json.dumps([{"sha": "abc1234def", "author": {"login": "dnivaux"}}]).encode()


def _racine(serveur) -> str:
    return serveur.url.rsplit("/", 1)[0]


def test_lire_main(serveur):
    serveur.reponses = [(200, COMMIT, {}), (200, YAML, {})]

    with httpx.Client() as client:
        lu = lire_main(
            "github:Beuhnnyto/GrosJournal@main",
            client,
            api=_racine(serveur),
            brut=_racine(serveur),
        )

    assert lu == ConfigDistante(yaml=YAML, commit="abc1234def", auteur="dnivaux")
    assert len(serveur.requetes) == 2


@pytest.mark.parametrize(
    "reponses, message",
    [
        ([(404, b"Not Found", {})], "404"),
        ([(403, b"rate limit", {})], "403"),
        ([(200, b"pas du json", {})], "réponse illisible"),
        ([(200, b"[]", {})], "aucun commit"),
        ([(200, COMMIT, {}), (500, b"", {})], "500"),
    ],
)
def test_lire_main_erreurs(serveur, reponses, message):
    serveur.reponses = reponses

    with httpx.Client() as client, pytest.raises(RegistreErreur, match=message):
        lire_main("github:a/b@main", client, api=_racine(serveur), brut=_racine(serveur))


def test_source_mal_ecrite():
    with httpx.Client() as client, pytest.raises(RegistreErreur, match="CONFIG_DEPUIS"):
        lire_main("Beuhnnyto/GrosJournal", client)
