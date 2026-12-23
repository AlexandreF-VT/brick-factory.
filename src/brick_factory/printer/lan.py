"""X2D sur le réseau local : place réservée, écrite et testée en phase H1.

La voie prévue est officielle : mode LAN + développeur activé sur l'imprimante, MQTT
chiffré (port 8883) pour les commandes et FTPS (port 990) pour les fichiers, sur la base de
bambulabs_api ; repli par Bambu Connect. Pas d'extraction de clé Bambu.

Rien ici ne parle à une imprimante : chaque appel le dit clairement. ``start`` devra
commencer par :func:`~brick_factory.printer.base.check_approval`, comme la simulée.
"""

from __future__ import annotations

from pathlib import Path
from typing import NoReturn

from brick_factory.config import Settings
from brick_factory.errors import BrickFactoryError
from brick_factory.printer.base import PrintApproval, PrinterState, PrinterStatus


class LanPrinter:
    name = "bambu_lan"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @staticmethod
    def _later() -> NoReturn:
        raise BrickFactoryError(
            "la liaison avec la vraie X2D sera écrite à la réception de l'imprimante (phase H1)"
        )

    def status(self) -> PrinterStatus:
        return PrinterStatus(PrinterState.OFFLINE, self.name, errors=["liaison X2D pas écrite"])

    def upload(self, sliced_3mf: Path) -> str:
        self._later()

    def start(self, remote_id: str, approval: PrintApproval | None, seconds: int) -> None:
        self._later()

    def bed_cleared(self) -> None:
        self._later()

    def stop(self) -> None:
        self._later()
