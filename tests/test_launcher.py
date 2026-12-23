from __future__ import annotations

import contextlib
import http.server
import os
import signal
import socket
import threading
from pathlib import Path

import pytest

from brick_factory.api import launcher
from brick_factory.config import Settings
from brick_factory.errors import BrickFactoryError


@pytest.fixture
def ready(settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    """Visionneuse factice compilée et port libre, connus aussi du programme lancé."""
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("visionneuse")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    monkeypatch.setenv("BRICK_FACTORY_VIEWER_DIST", str(dist))
    monkeypatch.setenv("BRICK_FACTORY_API_PORT", str(port))
    return Settings()


def test_needs_compiled_viewer(settings: Settings, tmp_path: Path) -> None:
    settings.viewer_dist = tmp_path / "absent"
    with pytest.raises(BrickFactoryError, match="npm run build"):
        launcher.ensure_running(settings)


def test_starts_once_then_replaces_old_version(
    ready: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[str] = []
    monkeypatch.setattr(launcher, "open_browser", lambda url: not opened.append(url))
    pids = set()
    try:
        assert launcher.show(ready)["browser"] == "ouvert"
        first = launcher.ensure_running(ready)
        pids.add(first["pid"])
        assert launcher.ensure_running(ready)["pid"] == first["pid"]
        assert opened == [launcher.base_url(ready)]

        # Après une mise à jour : l'ancienne visionneuse est arrêtée, une neuve démarre.
        outdated = {**first, "version": "0.0.1"}
        launcher._stop_outdated(ready, outdated)
        assert launcher.health(ready) is None
        second = launcher.ensure_running(ready)
        pids.add(second["pid"])
        assert second["pid"] != first["pid"]

        # Lancée à la main par quelqu'un d'autre : on n'y touche pas.
        with pytest.raises(BrickFactoryError, match="déjà"):
            launcher._stop_outdated(ready, {**outdated, "pid": 1})
    finally:
        for pid in pids:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGTERM)


def test_port_taken_by_another_program(ready: Settings) -> None:
    server = http.server.HTTPServer(
        ("127.0.0.1", ready.api_port), http.server.BaseHTTPRequestHandler
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with pytest.raises(BrickFactoryError, match="autre programme"):
            launcher.ensure_running(ready)
    finally:
        server.shutdown()
        server.server_close()


def test_keeps_a_newer_viewer(ready: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    """Claude encore ouvert sur l'ancienne version n'arrête pas la visionneuse mise à jour."""
    newer = {"app": "brick-factory", "version": "999.0.0", "pid": 1, "viewers": 0}
    monkeypatch.setattr(launcher, "health", lambda _: newer)
    assert launcher.ensure_running(ready) is newer
    assert launcher._is_older("0.7.0") and not launcher._is_older(launcher.__version__)


def test_prefers_the_mac_app(ready: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(launcher, "ensure_running", lambda _: {"viewers": 0})
    monkeypatch.setattr(launcher.desktop, "open_app", lambda: True)
    monkeypatch.setattr(launcher, "open_browser", lambda _: pytest.fail("navigateur"))
    assert "app" in launcher.show(ready)["browser"]
