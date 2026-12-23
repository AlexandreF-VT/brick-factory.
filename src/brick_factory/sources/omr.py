"""Téléchargement des modèles LDraw de sets existants (Official Model Repository).

Le modèle principal d'un set est à l'adresse ``<numéro>.mpd`` ; ses autres modèles,
quand il en a, à ``<numéro>_<Nom-Du-Modèle>.mpd``. Les fichiers restent dans le
cache : le dépôt de code est public et ne doit rien contenir de dérivé d'un set.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import httpx

from brick_factory.errors import BrickFactoryError, NoModelError, NotFoundError

BASE_URL = "https://library.ldraw.org/library/omr"
SETS_URL = "https://library.ldraw.org/omr/sets"

_MODEL_NAME = re.compile(r"[\w.()'&+-]+")


@dataclass(frozen=True, slots=True)
class Found:
    name: str
    data: bytes


def fetch(number: str, model_name: str | None, cache: Path) -> Found:
    """Modèle principal du set, ou celui nommé ``model_name`` ; gardé dans ``cache``."""
    name = _file_name(number, model_name)
    path = cache / name
    if path.is_file():
        return Found(name, path.read_bytes())
    try:
        with httpx.Client(
            transport=_transport(),
            headers={"User-Agent": "brick-factory"},
            follow_redirects=True,
            timeout=60,
        ) as client:
            response = client.get(f"{BASE_URL}/{name}")
    except httpx.HTTPError as error:
        raise BrickFactoryError(f"bibliothèque LDraw injoignable ({error})") from error
    if response.status_code == 404:
        wanted = f"le modèle « {model_name} » du set {number}" if model_name else f"le set {number}"
        message = (
            f"{wanted} n'est pas dans l'OMR (liste : {SETS_URL}). "
            "On peut importer un fichier .ldr ou .mpd local avec file."
        )
        raise NotFoundError(message) if model_name else NoModelError(message, number)
    if response.is_error:
        raise BrickFactoryError(f"la bibliothèque LDraw a répondu {response.status_code}")
    data = response.content
    if not data.removeprefix(b"\xef\xbb\xbf").lstrip().startswith((b"0", b"1")):
        raise BrickFactoryError(f"la réponse pour {name} n'est pas un modèle LDraw")
    cache.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".part")
    partial.write_bytes(data)
    partial.replace(path)
    return Found(name, data)


def _file_name(number: str, model_name: str | None) -> str:
    if model_name is None:
        return f"{number}.mpd"
    name = "-".join(model_name.split()).removesuffix(".mpd").removeprefix(f"{number}_")
    if not _MODEL_NAME.fullmatch(name):
        raise BrickFactoryError(f"nom de modèle invalide : {model_name}")
    return f"{number}_{name}.mpd"


def _transport() -> httpx.BaseTransport | None:
    """Transport réseau par défaut ; remplacé dans les tests."""
    return None
