"""Faits divers (TD 5) : les repérer, trouver leur commune et leur département.

Fonctions pures : ni base, ni réseau. La liste des communes vient de config/communes.csv
(scripts/communes.py) ; les règles, de config/faits_divers.yaml. Voir docs/faits_divers.md.

Un lieu n'est cherché que dans des tournures qui en annoncent un (« à Vannes », « près de
Toulouse », « (Tarn) », « Lorient : … » en tête de titre) : la France compte des communes nommées
Die, Bar ou Matignon, qu'on ne veut pas voir dans « à Matignon, le Premier ministre… ».
"""

import csv
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from gazette.normalisation import mots_titre
from gazette.themes import Affectation, Theme

MAJ = "A-ZÀ-ÖØ-Ý"  # une initiale majuscule, accentuée ou non
# un nom propre : initiale majuscule, puis jusqu'à 5 mots liés par espace ou trait d'union
NOM = rf"[{MAJ}][\w']*(?:[ -][\w']+){{0,5}}"
AVANT_COMMUNE = re.compile(
    r"(?:\bà|\bprès d[e']|\bà proximité d[e']|\baux abords d[e']|\bau large d[e']"
    r"|\b(?:la |cette )?(?:commune|ville|village) d[e']"
    r"|\bau (?:nord|sud|nord-est|nord-ouest|sud-est|sud-ouest) d[e']|\bà l'(?:est|ouest) d[e']"
    r"|\b(?P<article>au|aux))\s?"
    rf"(?P<nom>{NOM})"
)
# Le rôle d'une personne (« le maire de Béziers ») situe l'article, pas l'événement : ces tournures
# placent un fait divers déjà reconnu, mais ne font pas d'un article « Justice » un fait divers
# (sinon la condamnation de Robert Ménard, affaire nationale, en deviendrait un).
ROLE = re.compile(
    rf"(?:\bmaire d[e']|\bmairie d[e']|\bhabitante? d[e']|\bhabitants d[e'])\s?(?P<nom>{NOM})"
)
AVANT_DEPARTEMENT = re.compile(
    r"(?:\bdans l[ea] |\bdans l'|\bdans les |\ben |\bdu |\bdes |\bde la |\bde l')"
    rf"(?P<nom>{NOM})"
)
PARENTHESE = re.compile(rf"\((?P<nom>{NOM})\)")
DEBUT_TITRE = re.compile(rf"^(?P<nom>{NOM}?)\s*[:–-]\s")
COMMUNE_DANS_LIEN = re.compile(r"/(?P<slug>[a-z0-9-]+)-(?P<cp>\d{5})/")


@dataclass(frozen=True)
class Commune:
    nom: str
    code_insee: str
    departement: str
    codes_postaux: tuple[str, ...]
    population: int


@dataclass(frozen=True)
class Lieu:
    commune: Commune | None
    departement: str | None  # code (« 31 », « 2A ») ; celui de la commune s'il y en a une


@dataclass(frozen=True)
class ArticleAClasser:
    id: str
    titre: str
    extrait: str
    lien: str
    rubrique: str | None


@dataclass(frozen=True)
class FaitDivers:
    article_id: str
    signal: str  # ce qui l'a fait reconnaître : « rubrique:Faits divers », « mot:collision »…
    lieu: Lieu | None


@dataclass(frozen=True)
class ReglesFaitsDivers:
    rubriques: frozenset[str]
    chemins: frozenset[str]
    rubriques_justice: frozenset[str]
    chemins_justice: frozenset[str]
    mots_cles: tuple[str, ...]
    ignores: frozenset[str]
    juridictions: tuple[str, ...]


def charger_regles_fd(path: Path) -> ReglesFaitsDivers:
    d: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    try:
        return ReglesFaitsDivers(
            rubriques=frozenset(d["etiquettes"]["rubriques"]),
            chemins=frozenset(d["etiquettes"]["chemins"]),
            rubriques_justice=frozenset(d["justice"]["rubriques"]),
            chemins_justice=frozenset(d["justice"]["chemins"]),
            mots_cles=tuple(m.lower() for m in d["mots_cles"]),
            ignores=frozenset(d["lieux"]["ignores"]),
            juridictions=tuple(j.lower() for j in d["lieux"]["juridictions"]),
        )
    except (KeyError, TypeError) as exc:
        raise ValueError(f"faits_divers.yaml : section ou clé manquante ({exc})") from exc


def slug(texte: str) -> str:
    """« Saint-Brieuc » → « saint-brieuc » : la forme des noms dans les liens."""
    sans_accents = "".join(
        c for c in unicodedata.normalize("NFKD", texte.lower()) if not unicodedata.combining(c)
    )
    return re.sub(r"[^a-z0-9]+", "-", sans_accents).strip("-")


class Geographie:
    """Les communes et départements de France, indexés pour la recherche de lieux."""

    def __init__(self, communes: list[Commune], departements: dict[str, str], ignores=()):
        self.par_nom: dict[str, list[Commune]] = {}
        self.par_slug: dict[str, list[Commune]] = {}
        for c in communes:
            if c.nom in ignores:
                continue
            self.par_nom.setdefault(c.nom, []).append(c)
            self.par_slug.setdefault(slug(c.nom), []).append(c)
        self.departements = departements  # code → nom
        self.dep_par_nom = {nom: code for code, nom in departements.items()}

    @classmethod
    def depuis_fichiers(cls, dossier: Path, ignores=()) -> "Geographie":
        with (dossier / "communes.csv").open(encoding="utf-8") as f:
            communes = [
                Commune(
                    r["nom"],
                    r["code_insee"],
                    r["departement"],
                    tuple(r["codes_postaux"].split()),
                    int(r["population"] or 0),
                )
                for r in csv.DictReader(f)
            ]
        with (dossier / "departements.csv").open(encoding="utf-8") as f:
            departements = {r["code"]: r["nom"] for r in csv.DictReader(f)}
        return cls(communes, departements, ignores)

    # --- recherche -----------------------------------------------------------------------------

    @staticmethod
    def _prefixes(nom: str) -> list[str]:
        """« Vannes pendant trois » → [« Vannes pendant trois », « Vannes pendant », « Vannes »] :
        le plus long nom connu l'emporte (« Saint-Brieuc » avant « Saint »)."""
        coupures = [m.start() for m in re.finditer(r"[ -]", nom)] + [len(nom)]
        return [nom[:i] for i in sorted(coupures, reverse=True)]

    def _commune(self, nom: str, article: str | None = None) -> list[Commune]:
        for p in self._prefixes(nom):
            essais = [p]
            if article == "au":
                essais = [f"Le {p}"]  # « au Mans » → Le Mans
            elif article == "aux":
                essais = [f"Les {p}"]
            for e in essais:
                if e in self.par_nom:
                    return self.par_nom[e]
        return []

    def _departement(self, nom: str) -> str | None:
        for p in self._prefixes(nom):
            if p in self.dep_par_nom:
                return self.dep_par_nom[p]
        return None

    def lieu(
        self, titre: str, extrait: str, lien: str, juridictions=(), roles: bool = True
    ) -> Lieu | None:
        """La commune (et son département) de l'article, ou au moins son département.

        `roles=False` : sans les tournures de rôle (« maire de X »), seulement le lieu des faits.
        """
        texte = f"{titre}. {extrait}".replace("’", "'")
        titre = titre.replace("’", "'")
        departements: list[str] = []
        candidats: list[list[Commune]] = []

        # 1. le lien : letelegramme.fr/morbihan/vannes-56000/… (sûr)
        m = COMMUNE_DANS_LIEN.search(lien)
        if m:
            for c in self.par_slug.get(m["slug"], []):
                if m["cp"] in c.codes_postaux:
                    return Lieu(c, c.departement)

        # 2. les départements cités : « dans le Tarn », « (Haute-Garonne) », « Dordogne - … »
        for motif in (AVANT_DEPARTEMENT, PARENTHESE, DEBUT_TITRE):
            for m in motif.finditer(titre if motif is DEBUT_TITRE else texte):
                code = self._departement(m["nom"])
                if code:
                    departements.append(code)

        # 3. les communes : « à Vannes », « près de Toulouse », « (Albi) », « Lorient : … »
        motifs = (AVANT_COMMUNE, PARENTHESE, DEBUT_TITRE) + ((ROLE,) if roles else ())
        for motif in motifs:
            for m in motif.finditer(titre if motif is DEBUT_TITRE else texte):
                # les deux mots juste avant : « jugé à Paris », « cour d'assises à Paris » sont le
                # lieu du procès ; « jugé pour des viols commis à Bordeaux », celui des faits
                avant = re.findall(r"[\w']+", texte[: m.start()].lower())[-2:]
                if any(j in mot for mot in avant for j in juridictions):
                    continue
                # « (Vienne) », « Dordogne - … » : un département, pas la commune homonyme
                if motif in (AVANT_COMMUNE, ROLE) or not self._departement(m["nom"]):
                    homonymes = self._commune(m["nom"], m.groupdict().get("article"))
                    if homonymes:
                        candidats.append(homonymes)

        # parmi les homonymes : d'abord dans un département cité, sinon la plus peuplée
        for homonymes in candidats:
            dans_dep = [c for c in homonymes if c.departement in departements]
            if dans_dep:
                c = max(dans_dep, key=lambda c: c.population)
                return Lieu(c, c.departement)
        if candidats:
            c = max(candidats[0], key=lambda c: c.population)
            return Lieu(c, c.departement)
        if departements:
            return Lieu(None, departements[0])
        return None


def segments(lien: str) -> list[str]:
    """Les morceaux du chemin du lien : …/societe/faits-divers/… → [societe, faits-divers, …]."""
    chemin = re.sub(r"^https?://[^/]+", "", lien).split("?")[0]
    return [s for s in chemin.split("/") if s]


def classer(a: ArticleAClasser, regles: ReglesFaitsDivers, geo: Geographie) -> FaitDivers | None:
    """Le fait divers que représente l'article, ou None s'il n'en est pas un."""
    morceaux = segments(a.lien)
    lieu = geo.lieu(a.titre, a.extrait, a.lien, regles.juridictions)

    if a.rubrique in regles.rubriques:
        return FaitDivers(a.id, f"rubrique:{a.rubrique}", lieu)
    for s in morceaux:
        if s in regles.chemins:
            return FaitDivers(a.id, f"chemin:{s}", lieu)

    justice = a.rubrique in regles.rubriques_justice or any(
        s in regles.chemins_justice for s in morceaux
    )
    if justice:
        faits = geo.lieu(a.titre, a.extrait, a.lien, regles.juridictions, roles=False)
        if faits:  # une commune ou un département : le lieu des faits, pas celui d'un rôle
            return FaitDivers(a.id, "justice+lieu", lieu)

    if lieu:
        texte = f"{a.titre} {a.extrait}".lower().replace("’", "'")
        for mot in regles.mots_cles:
            if re.search(rf"\b{re.escape(mot)}", texte):
                return FaitDivers(a.id, f"mot:{mot}", lieu)
    return None


# --- l'arbre des faits divers d'un run --------------------------------------------------------

PREMIER_NUMERO = 1000  # les numéros BERTopic (sujets) restent en dessous
MOTS_CLES_ARBRE = 5


def noms_departements(dossier: Path) -> dict[str, str]:
    """{code: nom} depuis config/departements.csv."""
    with (dossier / "departements.csv").open(encoding="utf-8") as f:
        return {r["code"]: r["nom"] for r in csv.DictReader(f)}


def _mots_cles(titres: list[str]) -> tuple[str, ...]:
    """Les mots les plus fréquents des titres (à égalité, ordre alphabétique : reproductible)."""
    compte: dict[str, int] = {}
    for titre in titres:
        for mot in mots_titre(titre):
            compte[mot] = compte.get(mot, 0) + 1
    return tuple(m for m, _ in sorted(compte.items(), key=lambda x: (-x[1], x[0])))[
        :MOTS_CLES_ARBRE
    ]


def arbre_faits_divers(
    faits: list[dict[str, Any]], departements: dict[str, str]
) -> tuple[list[Theme], list[Affectation]]:
    """Faits divers > département > commune, et le nœud le plus précis de chaque fait divers.

    `faits` : lignes de db.faits_divers_recents (id, titre, commune, code_insee, departement).
    Un fait divers sans commune est rattaché à son département, sans lieu au nœud
    « lieu inconnu ». La taille d'un nœud compte tout son sous-arbre. Les parents passent
    avant leurs enfants ; à taille égale, l'ordre est alphabétique (reproductible).
    """
    if not faits:
        return [], []
    themes: list[Theme] = []
    affectations: list[Affectation] = []
    numero = PREMIER_NUMERO

    def ajouter(nom, groupe, type_, parent, departement=None, code_insee=None) -> int:
        nonlocal numero
        n = numero
        numero += 1
        themes.append(
            Theme(
                numero=n,
                nom=nom,
                mots_cles=_mots_cles([f["titre"] for f in groupe]),
                taille=len(groupe),
                type=type_,
                parent=parent,
                departement=departement,
                code_insee=code_insee,
            )
        )
        return n

    racine = ajouter("faits divers", faits, "faits_divers", None)
    par_dep: dict[str, list[dict[str, Any]]] = {}
    sans_lieu = []
    for f in faits:
        if f["departement"]:
            par_dep.setdefault(f["departement"], []).append(f)
        else:
            sans_lieu.append(f)

    for dep, groupe in sorted(par_dep.items(), key=lambda x: (-len(x[1]), x[0])):
        nom_dep = f"{departements.get(dep, dep)} ({dep})"
        n_dep = ajouter(nom_dep, groupe, "departement", racine, dep)
        par_commune: dict[str, list[dict[str, Any]]] = {}
        for f in groupe:
            if f["code_insee"]:
                par_commune.setdefault(f["code_insee"], []).append(f)
            else:
                affectations.append(Affectation(f["id"], n_dep, 1.0))
        for code, communes in sorted(
            par_commune.items(), key=lambda x: (-len(x[1]), x[1][0]["commune"])
        ):
            n_com = ajouter(communes[0]["commune"], communes, "commune", n_dep, dep, code)
            affectations.extend(Affectation(f["id"], n_com, 1.0) for f in communes)

    if sans_lieu:
        n_inconnu = ajouter("lieu inconnu", sans_lieu, "lieu_inconnu", racine)
        affectations.extend(Affectation(f["id"], n_inconnu, 1.0) for f in sans_lieu)
    return themes, sorted(affectations, key=lambda a: a.article_id)


def dessiner_arbre(noeuds: list[tuple[int, int | None, str, int]]) -> list[str]:
    """[(numero, parent, nom, taille)] → lignes « ├─ Toulouse — 6 », parents avant enfants."""
    enfants: dict[int | None, list[tuple[int, int | None, str, int]]] = {}
    for n in noeuds:
        enfants.setdefault(n[1], []).append(n)
    lignes: list[str] = []

    def visiter(noeud, prefixe: str, branche: str) -> None:
        numero, _, nom, taille = noeud
        lignes.append(f"{prefixe}{branche}{nom} — {taille}")
        suite = prefixe + ("" if not branche else "   " if branche == "└─ " else "│  ")
        fils = enfants.get(numero, [])
        for i, f in enumerate(fils):
            visiter(f, suite, "└─ " if i == len(fils) - 1 else "├─ ")

    for racine in enfants.get(None, []):
        visiter(racine, "", "")
    return lignes
