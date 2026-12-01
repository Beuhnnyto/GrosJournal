from datetime import UTC, datetime

from gazette.normalisation import (
    borner_extrait,
    date_utc,
    hote_et_chemin,
    mots_titre,
    nettoyer_texte,
    normaliser_article,
    normaliser_espaces,
    reparer_encodage,
    retirer_html,
    retirer_invisibles,
)

REPLI = "2026-11-30T09:38:00+00:00"


def test_retirer_html():
    assert retirer_html("<p>a&amp;b</p>") == "a&b"


def test_retirer_invisibles():
    # vu dans un vrai titre Ouest-France : un BOM (﻿) collé au milieu du titre
    assert retirer_invisibles("SaintéLyon 2026. ﻿Plusieurs") == "SaintéLyon 2026. Plusieurs"
    assert retirer_invisibles("a​b­c⁠d") == "abcd"


def test_reparer_encodage():
    # de l'UTF-8 relu comme du Windows-1252 : « é » devient « Ã© »
    assert reparer_encodage("DÃ©cision") == "Décision"
    assert reparer_encodage("Décision") == "Décision"  # rien à réparer : intact
    assert reparer_encodage("Ã€ bientôt ✓") == "Ã€ bientôt ✓"  # irréparable : intact


def test_normaliser_espaces():
    assert normaliser_espaces("  a\t\n b  ") == "a b"
    assert normaliser_espaces("a\xa0b") == "a b"  # espace insécable


def test_nettoyer_texte_idempotent():
    sales = ["<b>Été</b>&nbsp;﻿  chaud", "DÃ©cision  du <i>jour</i>", "  déjà propre "]
    for s in sales:
        assert nettoyer_texte(nettoyer_texte(s)) == nettoyer_texte(s)
    assert nettoyer_texte(sales[0]) == "Été chaud"
    assert nettoyer_texte(sales[1]) == "Décision du jour"


def test_borner_extrait():
    texte = "mot " * 100
    resultat = borner_extrait(texte, 20)
    assert len(resultat) <= 20
    assert resultat == "mot mot mot mot…"
    assert borner_extrait("court", 20) == "court"


def test_date_utc():
    assert date_utc("2026-11-30T10:00:00+01:00", REPLI) == (
        datetime(2026, 11, 30, 9, 0, tzinfo=UTC),
        False,
    )
    # pas de date dans le flux : on prend la date de collecte, et on le dit
    assert date_utc(None, REPLI) == (datetime(2026, 11, 30, 9, 38, tzinfo=UTC), True)


def test_hote_et_chemin():
    lien = "https://www.Ouest-France.fr/sport/x?utm_source=fluxpublicactu#top"
    assert hote_et_chemin(lien) == ("www.ouest-france.fr", "/sport/x")


def test_mots_titre():
    assert mots_titre("Rima Hassan condamnée à six mois…") == frozenset(
        {"rima", "hassan", "condamnee", "six", "mois"}
    )
    assert mots_titre("À la, de !") == frozenset()


def _brut(**champs):
    brut = {
        "id": "abc",
        "source": "Ouest-France",
        "lien": "https://www.ouest-france.fr/sport/x?utm_source=fluxpublicactu",
        "titre": "SaintéLyon 2026. ﻿Plusieurs participants volés",
        "resume": "",
        "publie_le": "2026-11-30T08:15:20+00:00",
        "recupere_le": REPLI,
        "rubrique": None,
        "payload": {},
    }
    return {**brut, **champs}


def test_normaliser_article():
    article = normaliser_article(_brut(), "articles_bruts/ouest-france/abc.json")

    assert article.titre == "SaintéLyon 2026. Plusieurs participants volés"
    assert article.publie_le == datetime(2026, 11, 30, 8, 15, 20, tzinfo=UTC)
    assert article.date_estimee is False
    assert (article.hote, article.chemin) == ("www.ouest-france.fr", "/sport/x")
    assert "saintelyon" in article.mots
    assert article.chemin_brut == "articles_bruts/ouest-france/abc.json"


def test_normaliser_article_sans_date():
    article = normaliser_article(_brut(publie_le=None, rubrique="  "), "x.json")

    assert article.publie_le == article.recupere_le
    assert article.date_estimee is True
    assert article.rubrique is None
