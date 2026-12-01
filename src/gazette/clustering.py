"""Lecture et vérification de config/clustering.yaml (TD 5).

Un fichier mal écrit doit échouer tout de suite, avec un message qui dit quoi corriger, plutôt que
de produire en silence des thèmes calculés avec de mauvais réglages.
"""

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

# Les clés autorisées et leur type. Une clé absente ou en trop est une erreur.
SCHEMA: dict[str, dict[str, type]] = {
    "planification": {"heure": int, "fenetre_heures": int, "min_articles": int},
    "modele": {"nom": str, "revision": str},
    "umap": {
        "n_neighbors": int,
        "n_components": int,
        "min_dist": float,
        "metric": str,
        "random_state": int,
        "compatibility_layout": bool,
    },
    "hdbscan": {"min_cluster_size": int, "min_cluster_fraction": float, "min_samples": int},
    "nommage": {"mots_cles": int, "mots_dans_le_nom": int, "ngram_max": int},
}
# Clés ajoutées après coup : absentes des anciennes versions du registre (TD 6), elles prennent
# une valeur qui garde l'ancien comportement, pour qu'un retour arrière reste possible.
OPTIONNELLES: dict[tuple[str, str], Any] = {
    ("hdbscan", "min_cluster_fraction"): 0.0,  # 0 : taille minimale fixe (min_cluster_size)
}
NOMS_TYPES = {int: "entier", float: "nombre", str: "texte", bool: "booléen"}


@dataclass(frozen=True)
class ConfigRegroupement:
    heure: int
    fenetre_heures: int
    min_articles: int
    modele_nom: str
    modele_revision: str
    umap: dict[str, Any]
    hdbscan: dict[str, Any]
    mots_cles: int
    mots_dans_le_nom: int
    ngram_max: int
    empreinte: str  # sha256 du fichier : deux runs avec la même empreinte ont les mêmes réglages
    brut: dict[str, dict[str, Any]]

    @property
    def modele(self) -> str:
        """Nom et révision : la clé du cache des vecteurs."""
        return f"{self.modele_nom}@{self.modele_revision}"

    def taille_min_theme(self, nb_articles: int) -> int:
        """La taille minimale d'un thème pour `nb_articles` : une part du jour, jamais moins que
        min_cluster_size. Fixe, le nombre de thèmes suivait le volume (2 thèmes sur 77 articles,
        27 sur 332) ; proportionnelle, il reste dans 5–15 (essais du 01/12/2026)."""
        part = round(self.hdbscan["min_cluster_fraction"] * nb_articles)
        return max(self.hdbscan["min_cluster_size"], part)

    def aplatir(self) -> dict[str, Any]:
        """{"umap.n_neighbors": 15, …} : la forme des paramètres d'un run MLflow."""
        return {f"{s}.{c}": v for s, cles in self.brut.items() for c, v in cles.items()}


def _verifier_type(fichier: str, nom: str, valeur: Any, attendu: type) -> Any:
    # bool est un int pour Python : True n'est accepté que là où un booléen est attendu
    ok = isinstance(valeur, attendu) and (attendu is bool or not isinstance(valeur, bool))
    if attendu is float and isinstance(valeur, int) and not isinstance(valeur, bool):
        ok, valeur = True, float(valeur)
    if not ok:
        raise ValueError(f"{fichier} : {nom} : {NOMS_TYPES[attendu]} attendu")
    return valeur


def verifier_sections(
    fichier: str,
    contenu: bytes,
    schema: dict[str, dict[str, type]],
    optionnelles: dict[tuple[str, str], Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """Lit un YAML à sections et le vérifie contre `schema` : clé absente, en trop ou mal typée =
    ValueError « <fichier> : section.clé : … ». Sert à clustering.yaml et evaluation.yaml."""
    donnees = yaml.safe_load(contenu) or {}
    if not isinstance(donnees, dict):
        raise ValueError(f"{fichier} : le fichier doit contenir des sections")

    brut: dict[str, dict[str, Any]] = {}
    for section in donnees:
        if section not in schema:
            raise ValueError(f"{fichier} : {section} : section inconnue")
    for section, cles in schema.items():
        valeurs = donnees.get(section)
        if not isinstance(valeurs, dict):
            raise ValueError(f"{fichier} : {section} : manquant")
        for cle in valeurs:
            if cle not in cles:
                raise ValueError(f"{fichier} : {section}.{cle} : clé inconnue")
        brut[section] = {}
        for cle, attendu in cles.items():
            if cle not in valeurs:
                if optionnelles and (section, cle) in optionnelles:
                    brut[section][cle] = optionnelles[(section, cle)]
                    continue
                raise ValueError(f"{fichier} : {section}.{cle} : manquant")
            brut[section][cle] = _verifier_type(fichier, f"{section}.{cle}", valeurs[cle], attendu)
    return brut


def charger_config(path: Path) -> ConfigRegroupement:
    return config_depuis_octets(path.read_bytes())


def config_depuis_octets(contenu: bytes) -> ConfigRegroupement:
    """La config d'après le contenu d'un clustering.yaml (fichier, registre ou GitHub)."""
    brut = verifier_sections("clustering.yaml", contenu, SCHEMA, OPTIONNELLES)
    return ConfigRegroupement(
        heure=brut["planification"]["heure"],
        fenetre_heures=brut["planification"]["fenetre_heures"],
        min_articles=brut["planification"]["min_articles"],
        modele_nom=brut["modele"]["nom"],
        modele_revision=brut["modele"]["revision"],
        umap=dict(brut["umap"]),
        hdbscan=dict(brut["hdbscan"]),
        mots_cles=brut["nommage"]["mots_cles"],
        mots_dans_le_nom=brut["nommage"]["mots_dans_le_nom"],
        ngram_max=brut["nommage"]["ngram_max"],
        empreinte=hashlib.sha256(contenu).hexdigest(),
        brut=brut,
    )
