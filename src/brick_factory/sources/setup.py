"""Mise en place des données externes (P0) : bibliothèque LDraw, catalogue Rebrickable.

On ne réécrit rien : on délègue aux outils en ligne de commande de pyldraw3
(``ldraw download``) et de rebrickable (``rebrickable refresh``), installés
avec l'extra ``ldraw``. Ces fonctions construisent la commande ; la CLI
``bf setup`` l'exécute.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

from brick_factory.config import Settings, get_settings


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


def rebrickable_refresh_command(force: bool = False) -> list[str]:
    """Commande qui télécharge le catalogue Rebrickable hors ligne (SQLite)."""
    command = [_console_script("rebrickable"), "refresh"]
    if force:
        command.append("--force")
    return command


def rebrickable_env(settings: Settings | None = None) -> dict[str, str]:
    """Environnement du sous-processus, avec la clé API si elle est configurée."""
    settings = settings or get_settings()
    env = dict(os.environ)
    if settings.rebrickable_api_key is not None:
        env["REBRICKABLE_API_KEY"] = settings.rebrickable_api_key.get_secret_value()
    return env


def run(command: list[str], env: dict[str, str] | None = None) -> int:
    """Exécute une commande en affichant sa sortie, renvoie son code de retour."""
    return subprocess.run(command, env=env, check=False).returncode
