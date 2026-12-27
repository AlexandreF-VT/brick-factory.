"""Ce que le moteur surveille tout seul : départ de nuit programmé et alertes iPhone."""

from __future__ import annotations

import asyncio
import logging
import os
import sqlite3
import subprocess
import sys

from brick_factory.config import Settings
from brick_factory.errors import BrickFactoryError
from brick_factory.project import alerts, night
from brick_factory.project.prints import PrintDesk
from brick_factory.project.store import Store

WATCH_S = 15.0
_LOG = logging.getLogger(__name__)


class StayAwake:
    """Empêche la veille automatique du Mac, écran éteint compris, tant qu'il y a à surveiller.

    ``-w`` : si le moteur s'arrête, le Mac redevient libre de dormir.
    """

    def __init__(self, program: str = "/usr/bin/caffeinate") -> None:
        self.program = program
        self.process: subprocess.Popen[bytes] | None = None

    def set(self, wanted: bool) -> None:
        running = self.process is not None and self.process.poll() is None
        if wanted and not running and sys.platform == "darwin":
            self.process = subprocess.Popen([self.program, "-i", "-w", str(os.getpid())])
        elif not wanted and running and self.process is not None:
            self.process.terminate()
            self.process.wait()
            self.process = None


def tick(store: Store, awake: StayAwake) -> None:
    """Un tour de surveillance."""
    if not alerts.enabled(store) and night.scheduled(store) is None:
        awake.set(False)
        return
    desk = PrintDesk(store)
    left = night.run_due(store, desk)
    status = desk.sync()
    awake.set(status.state.busy or night.scheduled(store) is not None)
    if not alerts.enabled(store):
        return
    if left is not None and not left["started"]:
        alerts.push(store, "Départ de nuit annulé", "Rien n'est parti : ouvre l'app.", urgent=True)
    alerts.deliver(store, desk, status)


async def keep_watching(settings: Settings) -> None:
    store, awake = Store(settings), StayAwake()
    try:
        while True:
            try:
                await asyncio.to_thread(tick, store, awake)
            except (BrickFactoryError, OSError, sqlite3.Error) as error:
                _LOG.warning("surveillance de l'imprimante : %s", error)
            await asyncio.sleep(WATCH_S)
    finally:
        awake.set(False)
