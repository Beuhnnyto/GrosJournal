"""Téléchargement d'un flux : en-têtes conditionnels, classement des erreurs, reprise (backoff)."""

import time
from collections.abc import Callable
from dataclasses import dataclass

import httpx

# Codes HTTP qui valent la peine d'un nouvel essai : le serveur est surchargé ou en maintenance.
STATUTS_TRANSITOIRES = frozenset({408, 429})  # + tous les 5xx


class ErreurTransitoire(Exception):
    """Panne passagère (503, timeout…) : on a réessayé, sans succès."""


class ErreurPermanente(Exception):
    """Panne qui ne se réglera pas en réessayant (404, 403, flux cassé…)."""


@dataclass(frozen=True)
class Reponse:
    statut: int  # 200, ou 304 si le flux n'a pas changé depuis le dernier passage
    contenu: bytes
    etag: str | None
    last_modified: str | None


def _est_transitoire(statut: int) -> bool:
    return statut >= 500 or statut in STATUTS_TRANSITOIRES


def _un_essai(
    url: str, headers: dict[str, str], timeout: float, etag: str | None, last_modified: str | None
) -> Reponse:
    try:
        r = httpx.get(url, headers=headers, timeout=timeout, follow_redirects=True)
    except httpx.TransportError as exc:  # timeout, connexion refusée, DNS…
        raise ErreurTransitoire(f"{type(exc).__name__} : {exc}") from exc

    if r.status_code == 304:
        # Rien de neuf : on garde les validateurs qu'on avait si le serveur ne les renvoie pas
        return Reponse(
            statut=304,
            contenu=b"",
            etag=r.headers.get("ETag", etag),
            last_modified=r.headers.get("Last-Modified", last_modified),
        )
    if r.is_success:
        return Reponse(
            statut=r.status_code,
            contenu=r.content,
            etag=r.headers.get("ETag"),
            last_modified=r.headers.get("Last-Modified"),
        )
    message = f"{r.status_code} {r.reason_phrase}"
    if _est_transitoire(r.status_code):
        raise ErreurTransitoire(message)
    raise ErreurPermanente(message)


def telecharger(
    url: str,
    *,
    user_agent: str,
    timeout: float,
    etag: str | None = None,
    last_modified: str | None = None,
    attentes: tuple[float, ...] = (2.0, 4.0),
    dormir: Callable[[float], None] = time.sleep,
) -> Reponse:
    """Télécharge le flux ; réessaie après chaque attente de `attentes` en cas d'erreur passagère.

    Avec les attentes par défaut : 3 essais au total, espacés de 2 s puis 4 s.
    Une erreur permanente remonte tout de suite, sans nouvel essai.
    """
    headers = {"User-Agent": user_agent}
    if etag:
        headers["If-None-Match"] = etag
    if last_modified:
        headers["If-Modified-Since"] = last_modified

    essais = len(attentes) + 1
    for numero in range(essais):
        try:
            return _un_essai(url, headers, timeout, etag, last_modified)
        except ErreurTransitoire as exc:
            if numero == essais - 1:
                raise ErreurTransitoire(f"{exc} (après {essais} essais)") from exc
            dormir(attentes[numero])
    raise AssertionError("inatteignable")
