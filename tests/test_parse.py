import json
from datetime import UTC, datetime

import pytest

from gazette.parse import (
    SUMMARY_MAX_CHARS,
    article_id,
    filtrer_payload,
    html_to_text,
    parse_feed,
    truncate,
)
from gazette.sources import Source

RECUPERE_LE = datetime(2026, 11, 13, 13, 37, tzinfo=UTC)
LE_MONDE = Source("Le Monde", "PQN", "National", "https://www.lemonde.fr/rss/une.xml")
OUEST_FRANCE = Source("Ouest-France", "PQR", "Bretagne", "https://www.ouest-france.fr/rss/une")

# Les champs demandés par la consigne du TD 3 (articles_bruts/)
CHAMPS = {
    "id",
    "source",
    "lien",
    "titre",
    "resume",
    "publie_le",
    "recupere_le",
    "rubrique",
    "payload",
}


def test_parse_le_monde_fixture(fixtures_dir):
    lecture = parse_feed((fixtures_dir / "le-monde-une.xml").read_bytes(), LE_MONDE, RECUPERE_LE)

    assert lecture.recus == 16
    assert len(lecture.articles) == 16
    first = lecture.articles[0]
    assert set(first) == CHAMPS
    assert first["source"] == "Le Monde"
    assert first["titre"] == "Ce que l’on sait de la panne d’Outlook et de Microsoft 365"
    assert first["lien"].startswith("https://www.lemonde.fr/pixels/article/2026/11/13/")
    assert first["id"] == article_id("Le Monde", first["lien"])
    # 11:42:43 +0100 dans le flux -> normalisé en UTC
    assert first["publie_le"] == "2026-11-13T10:42:43+00:00"
    assert first["recupere_le"] == RECUPERE_LE.isoformat()


def test_parse_ouest_france_fixture(fixtures_dir):
    content = (fixtures_dir / "ouest-france-une.xml").read_bytes()
    articles = parse_feed(content, OUEST_FRANCE, RECUPERE_LE).articles

    assert len(articles) == 10
    assert all(a["titre"] and a["lien"] and a["publie_le"] for a in articles)
    assert all(len(a["resume"]) <= SUMMARY_MAX_CHARS for a in articles)
    assert len({a["id"] for a in articles}) == len(articles)
    # Ouest-France met le texte dans <content:encoded> : il ne doit pas finir dans le brut
    assert all("content" not in a["payload"] for a in articles)


def test_payload_serialisable(fixtures_dir):
    # feedparser met des time.struct_time dans l'item : le JSON doit quand même passer
    for name, source in [("le-monde-une.xml", LE_MONDE), ("ouest-france-une.xml", OUEST_FRANCE)]:
        for article in parse_feed((fixtures_dir / name).read_bytes(), source, RECUPERE_LE).articles:
            json.dumps(article, ensure_ascii=False)


def test_meme_lien_deux_sources_ids_differents():
    # clé naturelle (source, lien) : une dépêche reprise par deux titres = deux articles
    lien = "https://exemple.fr/afp-depeche"
    assert article_id("Le Monde", lien) != article_id("Le Figaro", lien)
    assert article_id("Le Monde", lien) == article_id("Le Monde", lien)


FEED_WITH_EDGE_CASES = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">
  <channel>
    <title>Test</title>
    <item>
      <title>Titre &amp; <b>gras</b></title>
      <link> https://exemple.fr/a </link>
      <description>&lt;p&gt;Un &lt;a href="x"&gt;chap\xc3\xb4&lt;/a&gt;
        avec   espaces&lt;/p&gt;</description>
      <dc:creator>Jeanne Dupont</dc:creator>
      <category>Sport</category>
      <category>Football</category>
    </item>
    <item>
      <title>Sans lien</title>
    </item>
    <item>
      <link>https://exemple.fr/sans-titre</link>
    </item>
  </channel>
</rss>
"""


def test_parse_edge_cases():
    lecture = parse_feed(FEED_WITH_EDGE_CASES, LE_MONDE, RECUPERE_LE)

    assert lecture.recus == 3
    assert len(lecture.articles) == 1  # items sans titre ou sans lien ignorés
    article = lecture.articles[0]
    assert article["titre"] == "Titre & gras"
    assert article["resume"] == "Un chapô avec espaces"
    assert article["lien"] == "https://exemple.fr/a"
    assert article["publie_le"] is None  # pas de date : le repli se fera au nettoyage
    assert "Dupont" not in json.dumps(article, ensure_ascii=False)  # jamais l'auteur (RGPD)


def test_rubrique():
    article = parse_feed(FEED_WITH_EDGE_CASES, LE_MONDE, RECUPERE_LE).articles[0]
    assert article["rubrique"] == "Sport"  # la première catégorie du flux


def test_rubrique_absente(fixtures_dir):
    # le flux Ouest-France n'a pas de <category>
    content = (fixtures_dir / "ouest-france-une.xml").read_bytes()
    assert all(
        a["rubrique"] is None for a in parse_feed(content, OUEST_FRANCE, RECUPERE_LE).articles
    )


def test_parse_garbage_raises():
    with pytest.raises(ValueError, match="Flux illisible"):
        parse_feed(b"<html>Access Denied</html", LE_MONDE, RECUPERE_LE)


def test_html_to_text():
    assert html_to_text("<p>a&nbsp;<i>b</i>\n\nc</p>") == "a b c"


def test_truncate_cuts_on_word_boundary():
    text = "mot " * 100
    result = truncate(text, 20)
    assert len(result) <= 20
    assert result.endswith("…")
    assert result == "mot mot mot mot…"
    assert truncate("court", 20) == "court"


# Ce que la feuille de route exclut : « pas le texte intégral, pas les images, pas les
# commentaires ».
# Calqué sur ce que publient réellement Le Monde / Le Figaro (media:) et Ouest-France (enclosure).
FEED_AVEC_MEDIAS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/"
     xmlns:slash="http://purl.org/rss/1.0/modules/slash/"
     xmlns:wfw="http://wellformedweb.org/CommentAPI/">
  <channel>
    <title>Test</title>
    <item>
      <title>Un titre</title>
      <link>https://exemple.fr/article</link>
      <description>Le chapo.</description>
      <media:content url="https://img.exemple.fr/photo.jpg" medium="image" width="644">
        <media:credit scheme="urn:ebu">Jean Photographe / AFP</media:credit>
        <media:description>Une photo</media:description>
      </media:content>
      <media:thumbnail url="https://img.exemple.fr/mini.jpg"/>
      <enclosure url="https://img.exemple.fr/une.jpg" type="image/jpeg" length="0"/>
      <comments>https://exemple.fr/article#commentaires</comments>
      <slash:comments>42</slash:comments>
      <wfw:commentRss>https://exemple.fr/article/commentaires.rss</wfw:commentRss>
    </item>
  </channel>
</rss>
"""


def test_payload_sans_images_ni_credits_ni_commentaires():
    article = parse_feed(FEED_AVEC_MEDIAS, LE_MONDE, RECUPERE_LE).articles[0]
    brut = json.dumps(article, ensure_ascii=False)

    assert "img.exemple.fr" not in brut  # aucune adresse d'image, ni media:, ni enclosure
    assert "Photographe" not in brut  # le crédit photo est un nom de personne (RGPD)
    assert "commentaires" not in brut
    assert not {"comments", "slash_comments", "wfw_commentrss"} & set(article["payload"])
    # le lien vers l'article, lui, reste
    assert article["payload"]["links"] == [
        {"rel": "alternate", "type": "text/html", "href": "https://exemple.fr/article"}
    ]


def test_filtrer_payload_sur_un_payload_deja_ecrit():
    # sert à nettoyer les fichiers écrits avant la correction
    ancien = {
        "title": "Un titre",
        "media_content": [{"url": "https://img/x.jpg"}],
        "media_credit": [{"content": "Jean Photographe"}],
        "credit": "Jean Photographe",
        "links": [
            {"rel": "alternate", "href": "https://exemple.fr/a"},
            {"rel": "enclosure", "type": "image/jpeg", "href": "https://img/une.jpg"},
        ],
    }
    assert filtrer_payload(ancien) == {
        "title": "Un titre",
        "links": [{"rel": "alternate", "href": "https://exemple.fr/a"}],
    }
