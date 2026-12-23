"""Imprimante simulée : elle passe par les mêmes états qu'une vraie, en accéléré.

Son état tient dans un fichier, parce que le serveur de Claude, la visionneuse et la ligne
de commande sont des programmes séparés. La progression se déduit de l'heure : rien ne
tourne en arrière-plan. bambulab-virtual-printer imite le protocole réseau, utile
seulement pour l'adaptateur réel (H1).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any

from brick_factory.config import Settings, get_settings
from brick_factory.errors import BrickFactoryError
from brick_factory.printer.base import (
    PrintApproval,
    PrinterState,
    PrinterStatus,
    check_approval,
)
from brick_factory.project.signing import ApprovalKey

HEATING_S = 600.0
"""Chauffe simulée (temps de l'imprimante)."""
_ROOM_C, _NOZZLE_C, _BED_C, _CHAMBER_C = 22.0, 270.0, 90.0, 65.0


class SimulatedPrinter:
    name = "simulated"

    def __init__(
        self,
        settings: Settings | None = None,
        speed: float | None = None,
        fail_at: float | None = None,
    ) -> None:
        """``fail_at`` : avancement (0 à 1) où simuler une panne, pour les essais."""
        settings = settings or get_settings()
        self.folder = settings.data_dir / "simulated_printer"
        self.key = ApprovalKey(settings.approval_key_file)
        self.speed = speed or settings.simulated_speed
        self.fail_at = fail_at

    # --- État sur disque ----------------------------------------------------

    @property
    def _file(self) -> Path:
        return self.folder / "state.json"

    def _read(self) -> dict[str, Any]:
        try:
            state: dict[str, Any] = json.loads(self._file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return state

    def _write(self, state: dict[str, Any]) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        draft = self._file.with_name(f".state.{os.getpid()}")
        draft.write_text(json.dumps(state), encoding="utf-8")
        draft.replace(self._file)

    # --- Interface ----------------------------------------------------------

    def status(self) -> PrinterStatus:
        job = self._read()
        if not job:
            return PrinterStatus(PrinterState.IDLE, self.name, nozzle_temp_c=_ROOM_C,
                                 bed_temp_c=_ROOM_C, chamber_temp_c=_ROOM_C)  # fmt: skip
        elapsed = (time.time() - job["started"]) * job["speed"]
        total = HEATING_S + job["seconds"]
        progress = min(1.0, max(0.0, (elapsed - HEATING_S) / max(1, job["seconds"])))
        errors: list[str] = []
        fail_at = job.get("fail_at")
        if "stopped" in job:
            state, progress = PrinterState.ERROR, job["stopped"]
            errors = ["impression arrêtée : pièces inachevées sur le plateau"]
        elif fail_at is not None and progress >= fail_at:
            state, progress = PrinterState.ERROR, fail_at
            errors = ["panne simulée : pièce décollée du plateau"]
        elif elapsed >= total:
            state = PrinterState.FINISHED
        else:
            state = PrinterState.PRINTING if elapsed >= HEATING_S else PrinterState.PREPARING
        heat = min(1.0, elapsed / HEATING_S) if state.busy else 0.0
        return PrinterStatus(
            state=state,
            adapter=self.name,
            job=job["job"],
            progress=round(progress, 4),
            remaining_s=round(total - elapsed) if state.busy else 0,
            nozzle_temp_c=round(_ROOM_C + heat * (_NOZZLE_C - _ROOM_C), 1),
            bed_temp_c=round(_ROOM_C + heat * (_BED_C - _ROOM_C), 1),
            chamber_temp_c=round(_ROOM_C + heat * (_CHAMBER_C - _ROOM_C), 1),
            errors=errors,
        )

    def upload(self, sliced_3mf: Path) -> str:
        if not sliced_3mf.name.lower().endswith(".gcode.3mf"):
            raise BrickFactoryError("l'imprimante attend un plateau découpé (.gcode.3mf)")
        uploads = self.folder / "uploads"
        uploads.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(sliced_3mf, uploads / sliced_3mf.name)
        return sliced_3mf.name

    def start(self, remote_id: str, approval: PrintApproval | None, seconds: int) -> None:
        path = self.folder / "uploads" / remote_id
        if not re.fullmatch(r"[\w.-]+", remote_id) or not path.is_file():
            raise BrickFactoryError(f"plateau inconnu de l'imprimante : {remote_id}")
        check_approval(approval, self.key, self.name, path)
        state = self.status().state
        if state is not PrinterState.IDLE:
            raise BrickFactoryError(f"l'imprimante n'est pas libre (état : {state.value})")
        self._write(
            {
                "job": remote_id,
                "started": time.time(),
                "seconds": seconds,
                "speed": self.speed,
                "fail_at": self.fail_at,
            }
        )

    def bed_cleared(self) -> None:
        if self.status().state.busy:
            raise BrickFactoryError("une impression est en cours")
        self._write({})

    def stop(self) -> None:
        status = self.status()
        if not status.state.busy:
            raise BrickFactoryError("aucune impression en cours")
        self._write({**self._read(), "stopped": status.progress})
