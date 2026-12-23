"""Branche Claude Desktop sur le serveur MCP (``bf connect``).

Claude Desktop ne lit pas le PATH du Terminal : on écrit donc le chemin complet
du programme installé dans ``.venv``, sans toucher aux autres serveurs.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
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


def check_server(command: Path, timeout_s: float = 60.0) -> int:
    """Démarre le serveur comme le fait Claude, et compte ses outils."""
    requests: list[dict[str, Any]] = [
        {
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "bf-connect", "version": "1"},
            },
        },
        {"method": "notifications/initialized"},
        {"id": 2, "method": "tools/list"},
    ]
    process = subprocess.Popen(
        [str(command)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        cwd="/" if os.name == "posix" else None,  # Claude ne part pas du dossier du dépôt
    )
    alarm = threading.Timer(timeout_s, process.kill)
    alarm.start()
    try:
        assert process.stdin is not None and process.stdout is not None
        for request in requests:
            process.stdin.write(json.dumps({"jsonrpc": "2.0", **request}) + "\n")
        process.stdin.flush()
        for line in process.stdout:
            answer = json.loads(line)
            if answer.get("id") == 2:
                return len(answer["result"]["tools"])
    except (OSError, ValueError, KeyError):
        pass  # expliqué ci-dessous par la sortie d'erreur du serveur
    finally:
        alarm.cancel()
        process.kill()
        _, errors = process.communicate()
    reason = (errors.strip().splitlines() or ["aucune réponse"])[-1]
    raise BrickFactoryError(f"le serveur de Claude ne démarre pas : {reason}")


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
