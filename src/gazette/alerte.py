"""Alerte Discord : un message quand un contrôle casse, un autre quand il se rétablit.

Anti-spam : un contrôle faux qui le reste n'est pas re-signalé toutes les 30 min.
"""

from collections.abc import Mapping, Sequence

import httpx

from gazette.controles import ResultatControle

DISCORD_MAX = 2000  # Discord refuse un message plus long


def changements(precedents: Mapping[str, bool], resultats: Sequence[ResultatControle]) -> list[str]:
    """Les messages à envoyer : seulement pour les contrôles qui ont changé d'état.

    Sans historique (tout premier passage), l'état précédent compte comme « vrai » : un contrôle
    déjà faux sonne donc une fois.
    """
    messages = []
    for r in resultats:
        avant = precedents.get(r.id, True)
        if avant and not r.ok:
            messages.append(
                f"🔴 {r.id} : {r.valeur:g} (seuil {r.seuil:g}) — {r.message}. Voir `gazette etat`."
            )
        elif not avant and r.ok:
            messages.append(f"✅ {r.id} rétabli : {r.valeur:g} (seuil {r.seuil:g})")
    return messages


def envoyer_discord(url: str, texte: str, timeout: float = 10.0) -> None:
    """Poste `texte` sur le webhook ; lève httpx.HTTPError si l'envoi échoue."""
    reponse = httpx.post(url, json={"content": texte[:DISCORD_MAX]}, timeout=timeout)
    reponse.raise_for_status()


def raison_echec(exc: httpx.HTTPError) -> str:
    """Pourquoi l'envoi a échoué, SANS l'adresse du webhook (un secret : pas dans les logs).

    Le message d'une erreur httpx contient l'URL : on ne l'écrit donc jamais tel quel.
    """
    if isinstance(exc, httpx.HTTPStatusError):
        return f"Discord a répondu {exc.response.status_code}"
    return type(exc).__name__
