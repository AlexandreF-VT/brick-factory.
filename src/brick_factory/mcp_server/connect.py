"""Branche Claude Desktop sur le serveur MCP (``bf connect``).

Claude Desktop ne lit pas le PATH du Terminal : on écrit donc le chemin complet
du programme installé dans ``.venv``, sans toucher aux autres serveurs.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

from brick_factory.errors import BrickFactoryError

SERVER_NAME = "brick-factory"


def server_command() -> Path:
    """Programme ``brick-factory-mcp`` de l'environnement en cours."""
    path = Path(sys.executable).with_name("brick-factory-mcp")
    if not path.is_file():
        raise BrickFactoryError(f"{path} manque : lancer « uv sync --all-extras »")
    return path


def desktop_config_path() -> Path:
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    elif sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "Claude" / "claude_desktop_config.json"


def connect_desktop(config: Path, command: Path) -> bool:
    """Ajoute notre serveur au fichier de réglages. ``False`` s'il y est déjà.

    L'ancien fichier est gardé à côté (``.avant-brick-factory``).
    """
    data: Any = {}
    if config.is_file() and (text := config.read_text(encoding="utf-8")).strip():
        try:
            data = json.loads(text)
        except ValueError as error:
            raise BrickFactoryError(
                f"{config} n'est pas un JSON valide : le corriger, rien n'a été modifié"
            ) from error
    servers = data.setdefault("mcpServers", {}) if isinstance(data, dict) else None
    if not isinstance(servers, dict):
        raise BrickFactoryError(f"{config} a une forme inattendue : rien n'a été modifié")
    entry = {"command": str(command), "args": []}
    if servers.get(SERVER_NAME) == entry:
        return False
    servers[SERVER_NAME] = entry
    config.parent.mkdir(parents=True, exist_ok=True)
    if config.is_file():
        shutil.copy2(config, config.with_name(f"{config.name}.avant-brick-factory"))
    temporary = config.with_name(f"{config.name}.tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(config)
    return True
