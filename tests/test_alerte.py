import json

import httpx
import pytest

from gazette.alerte import changements, envoyer_discord, raison_echec
from gazette.controles import ResultatControle

C03_FAUX = ResultatControle("C03_taux_rejet_source", False, 0.92, 0.8, "Ouest-France 92 % (46/50)")
C03_VRAI = ResultatControle("C03_taux_rejet_source", True, 0.12, 0.8, "")
C01_VRAI = ResultatControle("C01_aucune_date_future", True, 0, 0, "aucun")


def test_premier_passage_deja_faux_alerte_une_fois():
    assert changements({}, [C01_VRAI, C03_FAUX]) == [
        "🔴 C03_taux_rejet_source : 0.92 (seuil 0.8) — Ouest-France 92 % (46/50)."
        " Voir `gazette etat`."
    ]


def test_faux_qui_reste_faux_ne_realerte_pas():
    assert changements({"C03_taux_rejet_source": False}, [C03_FAUX]) == []


def test_retour_a_la_normale():
    assert changements({"C03_taux_rejet_source": False}, [C03_VRAI]) == [
        "✅ C03_taux_rejet_source rétabli : 0.12 (seuil 0.8)"
    ]


def test_tout_va_bien_rien_a_dire():
    assert changements({}, [C01_VRAI, C03_VRAI]) == []


def test_envoyer_discord(serveur):
    serveur.reponses = [(204, b"", {})]  # Discord répond 204 No Content

    envoyer_discord(serveur.url, "test")

    assert json.loads(serveur.corps_recus[0]) == {"content": "test"}
    assert serveur.requetes[0]["Content-Type"] == "application/json"


def test_envoyer_discord_coupe_a_2000(serveur):
    # Discord refuse un message de plus de 2000 caractères : on coupe plutôt que de tout perdre
    serveur.reponses = [(204, b"", {})]

    envoyer_discord(serveur.url, "x" * 5000)

    assert len(json.loads(serveur.corps_recus[0])["content"]) == 2000


def test_envoyer_discord_erreur(serveur):
    serveur.reponses = [(400, b"", {})]
    with pytest.raises(httpx.HTTPStatusError):
        envoyer_discord(serveur.url, "test")


def test_raison_echec_ne_montre_pas_l_adresse(serveur):
    # l'adresse du webhook est un secret : elle ne doit jamais finir dans les logs Prefect
    serveur.reponses = [(404, b"", {})]
    with pytest.raises(httpx.HTTPStatusError) as erreur:
        envoyer_discord(serveur.url, "test")

    assert serveur.url in str(erreur.value)  # httpx, lui, met l'adresse dans son message
    assert raison_echec(erreur.value) == "Discord a répondu 404"
    assert raison_echec(httpx.ConnectError("refusé", request=None)) == "ConnectError"
