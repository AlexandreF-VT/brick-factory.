"""Démarre la visionneuse à la demande, depuis le serveur MCP ou ``bf preview``.

L'API tourne dans son propre programme, détaché : elle reste ouverte quand
Claude redémarre. Elle est reconnue par ``/api/health`` ; après une mise à jour,
l'ancienne version que nous avons lancée est remplacée.
"""

from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from typing import Any

import httpx

from brick_factory import __version__, desktop
from brick_factory.config import REPO_ROOT, Settings
from brick_factory.errors import BrickFactoryError

START_TIMEOUT_S = 20.0


def base_url(settings: Settings) -> str:
    return f"http://{settings.api_host}:{settings.api_port}"


def health(settings: Settings) -> dict[str, Any] | None:
    """Réponse de notre API, ou ``None`` si rien n'écoute sur le port."""
    try:
        response = httpx.get(f"{base_url(settings)}/api/health", timeout=2, trust_env=False)
        data = response.json()
    except httpx.TransportError:
        return None
    except ValueError:
        data = None
    if not isinstance(data, dict) or data.get("app") != "brick-factory":
        raise BrickFactoryError(
            f"le port {settings.api_port} est pris par un autre programme : "
            "choisir un autre port avec BRICK_FACTORY_API_PORT dans .env"
        )
    return data


def _pid_file(settings: Settings) -> Path:
    return settings.data_dir / "viewer.pid"


def _is_older(version: object) -> bool:
    """Version plus ancienne que ce programme.

    Une plus récente reste en place : après une mise à jour, le serveur de Claude encore
    ouvert est l'ancien, et il ne doit pas arrêter la nouvelle visionneuse.
    """

    def numbers(text: str) -> list[int]:
        return [int(n) for n in re.findall(r"\d+", text)]

    return numbers(str(version)) < numbers(__version__)


def _stop_outdated(settings: Settings, running: dict[str, Any]) -> None:
    """Arrête l'ancienne visionneuse, seulement si c'est bien celle que nous avons lancée."""
    path = _pid_file(settings)
    recorded = path.read_text(encoding="ascii").strip() if path.is_file() else ""
    if recorded != str(running.get("pid")):
        raise BrickFactoryError(
            f"une visionneuse en version {running.get('version')} tourne déjà : "
            "l'arrêter (Ctrl+C dans son Terminal) puis réessayer"
        )
    os.kill(int(recorded), signal.SIGTERM)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if health(settings) is None:
            return
        time.sleep(0.1)
    raise BrickFactoryError("l'ancienne visionneuse ne s'arrête pas : redémarrer le Mac")


def ensure_running(settings: Settings) -> dict[str, Any]:
    """Visionneuse prête à répondre ; la lance si besoin."""
    if not (settings.viewer_dist / "index.html").is_file():
        raise BrickFactoryError(
            "visionneuse non compilée : dans le dossier du dépôt, "
            "lancer « cd viewer && npm install && npm run build »"
        )
    running = health(settings)
    if running is not None:
        if not _is_older(running.get("version")):
            return running
        _stop_outdated(settings, running)

    settings.ensure_dirs()
    log_path = settings.data_dir / "viewer.log"
    with log_path.open("ab") as log:
        # stdout du serveur MCP est réservé au protocole : tout va dans le journal.
        process = subprocess.Popen(
            [sys.executable, "-m", "brick_factory", "serve", "api"],
            cwd=REPO_ROOT,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            start_new_session=True,
        )
    deadline = time.monotonic() + START_TIMEOUT_S
    while time.monotonic() < deadline:
        running = health(settings)
        if running is not None:
            _pid_file(settings).write_text(str(running["pid"]), encoding="ascii")
            return running
        if process.poll() is not None:
            break
        time.sleep(0.15)
    if process.poll() is None:
        process.terminate()
    raise BrickFactoryError(f"la visionneuse n'a pas démarré (détails : {log_path})")


def open_browser(url: str) -> bool:
    """Ouvre l'onglet, sans rien écrire sur stdout. ``False`` si aucun navigateur."""
    if sys.platform == "darwin":
        done = subprocess.run(["/usr/bin/open", url], capture_output=True, check=False)
        return done.returncode == 0
    try:
        return webbrowser.open(url)
    except webbrowser.Error:
        return False


def show(settings: Settings) -> dict[str, Any]:
    """Rend la visionneuse visible : la lance, puis ouvre l'app Mac, sinon un onglet."""
    running = ensure_running(settings)
    url = base_url(settings)
    if running.get("viewers", 0) > 0:
        return {"url": url, "browser": "déjà ouvert, mis à jour"}
    if desktop.open_app():
        return {"url": url, "browser": "ouvert dans l'app Brick Factory"}
    opened = open_browser(url)
    return {"url": url, "browser": "ouvert" if opened else "à ouvrir à la main"}
