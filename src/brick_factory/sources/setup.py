"""Mise en place de la bibliothèque LDraw (P0).

On ne réécrit rien : on délègue à l'outil en ligne de commande de pyldraw3
(``ldraw download``), installé avec l'extra ``ldraw``. Ces fonctions construisent
la commande ; la CLI ``bf setup`` l'exécute. Pour le catalogue Rebrickable, voir
``rebrickable_catalog.refresh``.
"""

from __future__ import annotations

import shutil
import subprocess
import sys


class MissingDependencyError(RuntimeError):
    """Un outil nécessaire n'est pas installé."""


def _console_script(name: str) -> str:
    """Trouve un script installé à côté de l'interpréteur courant, sinon dans le PATH."""
    from pathlib import Path

    beside = Path(sys.executable).with_name(name)
    if beside.exists():
        return str(beside)
    found = shutil.which(name)
    if found is None:
        raise MissingDependencyError(
            f"« {name} » est introuvable : installe l'extra ldraw (uv sync --extra ldraw)."
        )
    return found


def ldraw_download_command(version: str = "complete") -> list[str]:
    """Commande qui télécharge et décompresse la bibliothèque LDraw officielle."""
    return [_console_script("ldraw"), "download", "--version", version, "--yes"]


def run(command: list[str]) -> int:
    """Exécute une commande en affichant sa sortie, renvoie son code de retour."""
    return subprocess.run(command, check=False).returncode
