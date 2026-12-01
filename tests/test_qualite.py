import json
from datetime import UTC, datetime, timedelta

from gazette import qualite
from gazette.parse import article_id
from gazette.qualite import lire_a_trier
from gazette.sources import Source
from gazette.storage import chemin_article, ecrire_article

LE_MONDE = Source("Le Monde", "PQN", "National", "u")


def _brut(lien: str) -> dict:
    return {
        "id": article_id("Le Monde", lien),
        "source": "Le Monde",
        "lien": lien,
        "titre": "Un titre",
        "resume": "",
        "publie_le": "2026-11-30T09:00:00+00:00",
        "recupere_le": "2026-11-30T09:30:00+00:00",
        "rubrique": None,
        "payload": {},
    }


def test_lire_a_trier_saute_les_tries(tmp_path):
    deja, nouveau = _brut("https://exemple.fr/a"), _brut("https://exemple.fr/b")
    ecrire_article(tmp_path, LE_MONDE, deja)
    ecrire_article(tmp_path, LE_MONDE, nouveau)

    articles, erreurs = lire_a_trier(tmp_path, {deja["id"]})

    assert [a.id for a in articles] == [nouveau["id"]]
    assert articles[0].chemin_brut == f"articles_bruts/le-monde/{nouveau['id']}.json"
    assert erreurs == []


def test_lire_a_trier_fichier_illisible(tmp_path):
    # un fichier tronqué : sauté, signalé, et laissé en place pour être retenté au passage suivant
    path = chemin_article(tmp_path, LE_MONDE, "f" * 64)
    path.parent.mkdir(parents=True)
    path.write_text('{"tronq', encoding="utf-8")

    articles, erreurs = lire_a_trier(tmp_path, set())

    assert articles == []
    assert len(erreurs) == 1 and "f" * 64 in erreurs[0] and "illisible" in erreurs[0]
    assert path.exists()


def test_lire_a_trier_champ_manquant(tmp_path):
    # du JSON valide, mais pas un article (champ obligatoire absent) : même traitement
    brut = _brut("https://exemple.fr/c")
    del brut["recupere_le"]
    path = chemin_article(tmp_path, LE_MONDE, brut["id"])
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(brut), encoding="utf-8")

    articles, erreurs = lire_a_trier(tmp_path, set())

    assert articles == [] and len(erreurs) == 1


def test_purge_les_rejets_apres_le_brut(tmp_path, monkeypatch):
    # Un fichier brut est écrit quelques secondes APRÈS le recupere_le de son rejet (début du
    # passage). Si les deux étaient purgés au même instant limite, le rejet pourrait partir avant
    # son fichier, qui serait alors trié une seconde fois. Les rejets ont donc une heure de retard.
    limites = {}
    monkeypatch.setattr(
        qualite, "purger_bruts", lambda d, avant: limites.setdefault("bruts", avant) and 0
    )
    monkeypatch.setattr(
        qualite, "purger_rejets", lambda c, avant: limites.setdefault("rejets", avant) and 0
    )
    maintenant = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)

    qualite.purger(None, tmp_path, maintenant, jours=90)

    assert limites["bruts"] == maintenant - timedelta(days=90)
    assert limites["rejets"] == limites["bruts"] - timedelta(hours=1)


def test_vecteurs_perimes():
    """Après un retri, seul le vecteur d'un article resté propre dont le texte a changé périme."""
    from gazette.normalisation import normaliser_article
    from gazette.tri import Decision

    def decision(lien, titre, regle=None):
        brut = {**_brut(lien), "titre": titre, "resume": "extrait"}
        return Decision(normaliser_article(brut, "x.json"), regle)

    inchange = decision("https://lemonde.fr/a", "Titre A")
    modifie = decision("https://lemonde.fr/b", "Titre B, corrigé")
    nouveau = decision("https://lemonde.fr/c", "Titre C")
    rejete = decision("https://lemonde.fr/d", "Titre D modifié", "R11_doublon_approche")
    existants = {
        inchange.article.id: ("Titre A", "extrait"),
        modifie.article.id: ("Titre B", "extrait"),
        rejete.article.id: ("Titre D", "extrait"),  # rejeté : sa ligne part, en cascade
    }

    perimes = qualite.vecteurs_perimes([inchange, modifie, nouveau, rejete], existants)

    assert perimes == [modifie.article.id]
