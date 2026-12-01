"""Le juge de chaque run de regroupement (TD 6) : config/evaluation.yaml et le verdict.

Pas de base, pas de MLflow, pas de Prefect ici : regroupement.py lit l'historique en base et
enregistre le verdict ; la CI (gazette evaluer) appelle les mêmes fonctions sur un instantané.
"""

import hashlib
import statistics
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from gazette.clustering import verifier_sections

FICHIER = "evaluation.yaml"
SCHEMA: dict[str, dict[str, type]] = {
    "recale": {
        "part_bruit_max": float,
        "part_plus_gros_theme_max": float,
        "nb_themes_min": int,
        "silhouette_min": float,
    },
    "alerte": {"part_bruit_max": float, "part_plus_gros_theme_max": float, "silhouette_min": float},
    "derive": {"jours_consecutifs": int, "ecart_relatif_max": float, "historique_jours": int},
    "relecture": {"taille_echantillon": int, "bien_places_min": int},
}


@dataclass(frozen=True)
class ConfigEvaluation:
    recale: dict[str, float]  # un seul seuil franchi → verdict « recale »
    alerte: dict[str, float]  # franchi plusieurs jours de suite → verdict « revue »
    jours_consecutifs: int
    ecart_relatif_max: float
    historique_jours: int
    taille_echantillon: int
    bien_places_min: int
    empreinte: str  # sha256 du fichier, tracée sur chaque run


def charger_evaluation(path: Path) -> ConfigEvaluation:
    contenu = path.read_bytes()
    brut = verifier_sections(FICHIER, contenu, SCHEMA)
    return ConfigEvaluation(
        recale=dict(brut["recale"]),
        alerte=dict(brut["alerte"]),
        jours_consecutifs=brut["derive"]["jours_consecutifs"],
        ecart_relatif_max=brut["derive"]["ecart_relatif_max"],
        historique_jours=brut["derive"]["historique_jours"],
        taille_echantillon=brut["relecture"]["taille_echantillon"],
        bien_places_min=brut["relecture"]["bien_places_min"],
        empreinte=hashlib.sha256(contenu).hexdigest(),
    )


@dataclass(frozen=True)
class JourEvalue:
    """Le verdict d'un jour passé (le run le plus récent de ce jour), pour la règle de dérive."""

    jour: date
    verdict: str
    alertes: tuple[str, ...]
    metriques: dict[str, float]


@dataclass(frozen=True)
class Verdict:
    statut: str  # accepte | revue | recale
    raisons: tuple[str, ...]  # lisibles : « part_bruit 0.52 > 0.40 », « alerte : … »
    alertes: tuple[str, ...]  # codes, comparés d'un jour à l'autre : part_bruit, silhouette, …


# (code, métrique, seuil de config, sens) : « max » = franchi si la valeur dépasse le seuil
SEUILS = [
    ("part_bruit", "part_bruit", "part_bruit_max", "max"),
    ("part_plus_gros_theme", "part_plus_gros_theme", "part_plus_gros_theme_max", "max"),
    ("nb_themes", "nb_themes", "nb_themes_min", "min"),
    ("silhouette", "silhouette", "silhouette_min", "min"),
]
ECARTS = [("ecart_nb_themes", "nb_themes"), ("ecart_taille_mediane", "taille_mediane")]
MIN_JOURS_MEDIANE = 3  # en dessous, la médiane ne veut rien dire : pas de comparaison


def _nombre(metrique: str, valeur: float) -> str:
    return str(int(valeur)) if metrique == "nb_themes" else f"{valeur:.2f}"


def _franchis(mesures: dict[str, float], seuils: dict[str, float]) -> list[tuple[str, str]]:
    """(code, texte) de chaque seuil franchi ; une métrique absente (silhouette) est ignorée."""
    franchis = []
    for code, metrique, cle, sens in SEUILS:
        if cle not in seuils or metrique not in mesures:
            continue
        valeur, seuil = mesures[metrique], seuils[cle]
        if (sens == "max" and valeur > seuil) or (sens == "min" and valeur < seuil):
            signe = ">" if sens == "max" else "<"
            texte = f"{metrique} {_nombre(metrique, valeur)} {signe} {_nombre(metrique, seuil)}"
            franchis.append((code, texte))
    return franchis


def _ecarts(
    mesures: dict[str, float], historique: list[JourEvalue], config: ConfigEvaluation
) -> list[tuple[str, str]]:
    retenus = [j for j in historique[: config.historique_jours] if j.verdict != "recale"]
    ecarts = []
    for code, metrique in ECARTS:
        passees = [j.metriques[metrique] for j in retenus if metrique in j.metriques]
        if len(passees) < MIN_JOURS_MEDIANE or metrique not in mesures:
            continue
        mediane = statistics.median(passees)
        if mediane and abs(mesures[metrique] - mediane) / mediane > config.ecart_relatif_max:
            part = abs(mesures[metrique] - mediane) / mediane
            texte = (
                f"{metrique} {_nombre(metrique, mesures[metrique])} s'écarte de {part:.0%} "
                f"de sa médiane ({_nombre(metrique, mediane)})"
            )
            ecarts.append((code, texte))
    return ecarts


def juger(
    mesures: dict[str, float], historique: list[JourEvalue], config: ConfigEvaluation
) -> Verdict:
    """Le verdict d'un run d'après ses métriques et les jours précédents (plus récent d'abord).

    recale : un seuil « recale » franchi. revue : une alerte du jour figurait aussi dans les
    alertes de chacun des `jours_consecutifs - 1` jours précédents. Sinon accepte.
    """
    recalages = _franchis(mesures, config.recale)
    alertes = _franchis(mesures, config.alerte) + _ecarts(mesures, historique, config)
    codes = tuple(code for code, _ in alertes)
    raisons = tuple(texte for _, texte in recalages) + tuple(f"alerte : {t}" for _, t in alertes)
    if recalages:
        return Verdict("recale", raisons, codes)
    precedents = historique[: config.jours_consecutifs - 1]
    persistante = len(precedents) == config.jours_consecutifs - 1 and any(
        all(code in j.alertes for j in precedents) for code in codes
    )
    return Verdict("revue" if persistante else "accepte", raisons, codes)
