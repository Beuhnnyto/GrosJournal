"""L'instantané des vecteurs d'hier, pour évaluer un changement de réglages dans la CI (TD 6).

La CI de GitHub ne voit pas notre base. On lui donne un fichier commité avec la PR :
evaluation/instantane.npz, les vecteurs (384 nombres) des articles d'une fenêtre, sans aucun
texte de presse (le dépôt est public). Les seuils ne portent que sur des métriques calculées à
partir des vecteurs : UMAP + HDBSCAN (themes.grouper) suffisent, sans c-TF-IDF ni textes.
"""

from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np

from gazette.clustering import ConfigRegroupement
from gazette.evaluation import ConfigEvaluation, Verdict, juger
from gazette.themes import affectations_depuis, grouper, metriques

CHEMIN = Path("evaluation/instantane.npz")
CLES = {"jour", "ids", "vecteurs", "modele"}


@dataclass(frozen=True)
class Instantane:
    jour: date  # dernier jour de la fenêtre exportée
    ids: list[str]  # sha256 des articles (pas de texte)
    vecteurs: np.ndarray  # une ligne par id, float32
    modele: str  # nom@révision du modèle de vecteurs : doit être celui de la config évaluée


def ecrire_instantane(chemin: Path, inst: Instantane) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    with chemin.open("wb") as fichier:  # un objet fichier : savez n'ajoute pas de « .npz »
        np.savez_compressed(
            fichier,
            jour=np.array(inst.jour.isoformat()),
            ids=np.array(inst.ids),
            vecteurs=inst.vecteurs.astype(np.float32),
            modele=np.array(inst.modele),
        )


def lire_instantane(chemin: Path) -> Instantane:
    try:
        with np.load(chemin, allow_pickle=False) as fichier:
            if set(fichier.files) != CLES:
                raise ValueError(f"clés {sorted(fichier.files)}, attendu {sorted(CLES)}")
            return Instantane(
                jour=date.fromisoformat(str(fichier["jour"])),
                ids=[str(i) for i in fichier["ids"]],
                vecteurs=fichier["vecteurs"].astype(np.float32),
                modele=str(fichier["modele"]),
            )
    except (OSError, ValueError, KeyError) as exc:
        raise ValueError(f"instantané illisible : {chemin} ({exc})") from exc


def evaluer_instantane(
    inst: Instantane, config: ConfigRegroupement, config_eval: ConfigEvaluation
) -> tuple[dict[str, float], Verdict]:
    """Regroupe les vecteurs avec la config (UMAP + HDBSCAN), puis juge. Pas d'historique en CI :
    seulement les seuils (la dérive se juge sur le serveur, jour après jour)."""
    if inst.modele != config.modele:
        raise ValueError(f"instantané fait avec {inst.modele}, la config utilise {config.modele}")
    ordre = sorted(range(len(inst.ids)), key=lambda i: inst.ids[i])  # comme le pipeline
    ids = [inst.ids[i] for i in ordre]
    etiquettes = grouper(inst.vecteurs[ordre], config)
    vecteurs = {i: inst.vecteurs[k] for i, k in zip(ids, ordre, strict=True)}
    mesures = metriques(affectations_depuis(ids, etiquettes), vecteurs)
    return mesures, juger(mesures, [], config_eval)


def resume_markdown(inst: Instantane, mesures: dict[str, float], verdict: Verdict) -> str:
    """Le résumé du job CI « evaluer » ($GITHUB_STEP_SUMMARY)."""
    lignes = [
        f"## Évaluation des réglages sur l'instantané du {inst.jour:%d/%m/%Y}",
        "",
        f"verdict : **{verdict.statut}** ({len(inst.ids)} articles)",
        "",
        "| métrique | valeur |",
        "|---|---:|",
    ]
    lignes += [f"| {nom} | {valeur:g} |" for nom, valeur in mesures.items()]
    if verdict.raisons:
        lignes += ["", *[f"- {r}" for r in verdict.raisons]]
    return "\n".join(lignes) + "\n"
