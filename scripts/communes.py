"""Télécharge la liste officielle des communes et des départements (geo.api.gouv.fr, données
INSEE) et écrit config/communes.csv et config/departements.csv.

Lancé à la main, rarement (une fusion de communes par an, environ) ; les deux fichiers sont
versionnés dans le dépôt : le repérage des lieux (faits_divers.py) ne dépend d'aucun réseau.

    python3 scripts/communes.py
"""

import csv
import json
import urllib.request
from pathlib import Path

API = "https://geo.api.gouv.fr"
CONFIG = Path(__file__).resolve().parent.parent / "config"


def lire(chemin: str) -> list[dict]:
    requete = urllib.request.Request(f"{API}{chemin}", headers={"User-Agent": "gazette"})
    with urllib.request.urlopen(requete, timeout=60) as reponse:
        return json.load(reponse)


def main() -> None:
    communes = lire("/communes?fields=nom,code,codeDepartement,codesPostaux,population")
    departements = lire("/departements?fields=nom,code")
    with (CONFIG / "communes.csv").open("w", encoding="utf-8", newline="") as f:
        ecrivain = csv.writer(f, lineterminator="\n")
        ecrivain.writerow(["nom", "code_insee", "departement", "codes_postaux", "population"])
        for c in sorted(communes, key=lambda c: c["code"]):
            ecrivain.writerow(
                [
                    c["nom"],
                    c["code"],
                    c["codeDepartement"],
                    " ".join(c.get("codesPostaux", [])),
                    c.get("population", 0),
                ]
            )
    with (CONFIG / "departements.csv").open("w", encoding="utf-8", newline="") as f:
        ecrivain = csv.writer(f, lineterminator="\n")
        ecrivain.writerow(["code", "nom"])
        for d in sorted(departements, key=lambda d: d["code"]):
            ecrivain.writerow([d["code"], d["nom"]])
    print(f"{len(communes)} communes, {len(departements)} départements écrits dans {CONFIG}")


if __name__ == "__main__":
    main()
