"""Règles d'exclusion : lecture de regles.toml et décision pour un article (fonctions pures).

Les deux règles de doublon (R10, R11) ont besoin des autres articles : elles sont appliquées par
tri.py, après celles-ci.
"""

import re
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from gazette.normalisation import ArticleNormalise

CHAMPS = frozenset({"titre", "resume", "rubrique", "chemin", "hote"})
DOUBLONS = ("R10_doublon_exact", "R11_doublon_approche")
# règle intégrée → paramètres obligatoires dans regles.toml
PARAMETRES = {
    "R01_titre_vide": (),
    "R02_encodage_casse": (),
    "R03_date_future": ("tolerance_minutes",),
    "R04_perime": ("jours",),
    "R10_doublon_exact": ("fenetre_heures",),
    "R11_doublon_approche": ("meme_source", "autres_sources", "fenetre_heures"),
}
INTEGREES = frozenset(PARAMETRES)
CLES_NON_PARAMETRES = frozenset({"id", "sorte", "champs", "motif", "description"})
# ce qui reste illisible après reparer_encodage
ENCODAGE_CASSE = re.compile("Ã.|â€|�")


@dataclass(frozen=True)
class Regle:
    id: str
    sorte: Literal["motif", "integree"]
    champs: tuple[str, ...] = ()
    motif: re.Pattern[str] | None = None
    params: Mapping[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class ConfigQualite:
    regles: tuple[Regle, ...]
    controles: Mapping[str, float]
    purge_jours: int


def _regle(brute: dict, fichier: str) -> Regle:
    rid = brute.get("id", "?")

    def erreur(message: str) -> ValueError:
        return ValueError(f"{fichier} : {rid} : {message}")

    params = {k: v for k, v in brute.items() if k not in CLES_NON_PARAMETRES}
    sorte = brute.get("sorte")
    if sorte == "motif":
        champs = tuple(brute.get("champs") or ())
        inconnus = [c for c in champs if c not in CHAMPS]
        if not champs or inconnus:
            raise erreur(f"champ inconnu ({', '.join(inconnus) or 'aucun champ'})")
        try:
            motif = re.compile(brute.get("motif", ""), re.IGNORECASE)
        except re.error as exc:
            raise erreur(f"motif invalide ({exc})") from exc
        return Regle(rid, "motif", champs, motif, params)
    if sorte == "integree":
        if rid not in INTEGREES:
            raise erreur("règle intégrée inconnue")
        manquants = [p for p in PARAMETRES[rid] if p not in params]
        if manquants:
            raise erreur(f"paramètre manquant ({', '.join(manquants)})")
        return Regle(rid, "integree", params=params)
    raise erreur(f"sorte inconnue ({sorte!r}) : « motif » ou « integree »")


def charger_regles(path: Path) -> ConfigQualite:
    """Lit et valide regles.toml ; lève ValueError avec un message qui nomme la règle fautive."""
    donnees = tomllib.loads(path.read_text(encoding="utf-8"))
    regles: list[Regle] = []
    for brute in donnees.get("regle", []):
        regle = _regle(brute, path.name)
        if any(r.id == regle.id for r in regles):
            raise ValueError(f"{path.name} : {regle.id} : id en double")
        if regle.id not in DOUBLONS and any(r.id in DOUBLONS for r in regles):
            raise ValueError(
                f"{path.name} : {regle.id} : placée après les règles de doublon "
                "(elles passent toujours en dernier)"
            )
        regles.append(regle)
    return ConfigQualite(
        regles=tuple(regles),
        controles=donnees.get("controles", {}),
        purge_jours=int(donnees.get("purge", {}).get("jours", 90)),
    )


def _integree(article: ArticleNormalise, regle: Regle) -> str | None:
    """Le détail du rejet si la règle intégrée s'applique, sinon None."""
    if regle.id == "R01_titre_vide":
        return None if any(c.isalpha() for c in article.titre) else "titre vide"
    if regle.id == "R02_encodage_casse":
        for nom in ("titre", "resume"):
            trouve = ENCODAGE_CASSE.search(getattr(article, nom))
            if trouve:
                return f"{nom} : {trouve.group(0)}"
        return None
    if regle.id == "R03_date_future":
        avance = article.publie_le - article.recupere_le
        if avance.total_seconds() > regle.params["tolerance_minutes"] * 60:
            heures = int(avance.total_seconds() // 3600)
            quand = f"{heures} h" if heures else f"{int(avance.total_seconds() // 60)} min"
            return f"publié {quand} après la collecte"
        return None
    if regle.id == "R04_perime":
        retard = article.recupere_le - article.publie_le
        if retard.total_seconds() > regle.params["jours"] * 86400:
            return f"publié {retard.days} jours avant la collecte"
        return None
    return None


def _motif(article: ArticleNormalise, regle: Regle) -> str | None:
    assert regle.motif is not None
    for nom in regle.champs:
        valeur = getattr(article, nom) or ""
        trouve = regle.motif.search(valeur)
        if trouve:
            # pour l'hôte, l'hôte entier est plus parlant que le morceau trouvé
            return f"{nom} : {valeur if nom == 'hote' else trouve.group(0).lower()}"
    return None


def premiere_regle(article: ArticleNormalise, regles: Sequence[Regle]) -> tuple[str, str] | None:
    """(id, détail) de la première règle qui rejette l'article, hors doublons ; None = gardé."""
    for regle in regles:
        if regle.id in DOUBLONS:
            continue
        detail = _motif(article, regle) if regle.sorte == "motif" else _integree(article, regle)
        if detail:
            return regle.id, detail
    return None
