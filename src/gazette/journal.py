"""Journal structuré : une ligne JSON par événement, dans data/journal/collecte-AAAA-MM-JJ.jsonl.

La ligne lisible (« Le Monde | ok | reçus=… ») reste dans les logs Prefect pour les humains.
Ce fichier-ci est fait pour être relu par un programme : compter les échecs de la semaine,
tracer des courbes plus tard (Grafana, cadrage §5). Format JSON Lines : une ligne = un objet.
"""

import json
from datetime import datetime
from pathlib import Path
from typing import Any, get_args

from gazette.collect import Bilan, EtatSource, Statut


def evenement_source(etat: EtatSource, bilan: Bilan, maintenant: datetime) -> dict[str, Any]:
    """L'événement d'une source pour ce passage. `etat` est l'état *après* le passage."""
    return {
        "horodatage": maintenant.isoformat(),
        "evenement": "source_collectee",
        "source": etat.source.name,
        "statut": bilan.statut,
        "recus": bilan.recus,
        "ecrits": bilan.ecrits,
        "ignores": bilan.ignores,
        "duree_s": round(bilan.duree, 3),
        "echecs_consecutifs": etat.echecs_consecutifs,
        # pour une source en sommeil, l'erreur qui l'a endormie
        "erreur": bilan.erreur or (etat.derniere_erreur if bilan.statut == "sommeil" else None),
    }


def evenement_passage(bilans: list[Bilan], maintenant: datetime, duree: float) -> dict[str, Any]:
    """Les compteurs du passage, toutes sources confondues."""
    return {
        "horodatage": maintenant.isoformat(),
        "evenement": "passage_termine",
        "sources": len(bilans),
        **{statut: sum(b.statut == statut for b in bilans) for statut in get_args(Statut)},
        "recus": sum(b.recus for b in bilans),
        "ecrits": sum(b.ecrits for b in bilans),
        "ignores": sum(b.ignores for b in bilans),
        "duree_s": round(duree, 3),
    }


def ecrire_evenement(data_dir: Path, evenement: dict[str, Any]) -> Path:
    """Ajoute l'événement au journal du jour (UTC, d'après son horodatage) ; renvoie le fichier."""
    chemin = data_dir / "journal" / f"collecte-{evenement['horodatage'][:10]}.jsonl"
    chemin.parent.mkdir(parents=True, exist_ok=True)
    with chemin.open("a", encoding="utf-8") as f:
        f.write(json.dumps(evenement, ensure_ascii=False) + "\n")
    return chemin
