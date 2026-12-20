"""Imprimante simulée (squelette P0, complétée en P6).

Elle permet de tester toute la chaîne « slicing → envoi → suivi » sans X2D.
En P6, on évaluera bambulab-virtual-printer pour simuler aussi le protocole.
"""

from __future__ import annotations

from pathlib import Path

from brick_factory.printer.base import PrinterState, PrinterStatus


class SimulatedPrinter:
    name = "simulated"

    def __init__(self) -> None:
        self._uploads: dict[str, Path] = {}
        self._job: str | None = None
        self._state = PrinterState.IDLE

    def status(self) -> PrinterStatus:
        return PrinterStatus(state=self._state, adapter=self.name, job=self._job)

    def upload(self, sliced_3mf: Path) -> str:
        if sliced_3mf.suffix.lower() != ".3mf":
            raise ValueError("l'imprimante attend un fichier .3mf slicé")
        remote_id = sliced_3mf.name
        self._uploads[remote_id] = sliced_3mf
        return remote_id

    def start(self, remote_id: str, approval_token: str) -> None:
        if not approval_token:
            raise PermissionError("impression refusée : aucun jeton de validation")
        if remote_id not in self._uploads:
            raise KeyError(f"plateau inconnu : {remote_id}")
        self._job = remote_id
        self._state = PrinterState.PRINTING

    def stop(self) -> None:
        self._job = None
        self._state = PrinterState.IDLE
