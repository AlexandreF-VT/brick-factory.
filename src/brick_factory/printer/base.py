"""Interface commune des adaptateurs d'imprimante."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Protocol, runtime_checkable


class PrinterState(StrEnum):
    IDLE = "idle"
    PRINTING = "printing"
    PAUSED = "paused"
    FINISHED = "finished"
    ERROR = "error"
    OFFLINE = "offline"


@dataclass(frozen=True, slots=True)
class PrinterStatus:
    state: PrinterState
    adapter: str
    job: str | None = None
    progress: float = 0.0
    """Progression de 0 à 1."""
    nozzle_temp_c: float | None = None
    bed_temp_c: float | None = None
    chamber_temp_c: float | None = None
    errors: list[str] = field(default_factory=list)


@runtime_checkable
class PrinterAdapter(Protocol):
    """Ce que chaque adaptateur (simulé, LAN X2D, Bambu Connect) doit fournir."""

    name: str

    def status(self) -> PrinterStatus: ...

    def upload(self, sliced_3mf: Path) -> str:
        """Dépose un plateau slicé sur l'imprimante et renvoie son identifiant distant."""
        ...

    def start(self, remote_id: str, approval_token: str) -> None:
        """Démarre l'impression. Doit refuser sans jeton valide (vérifié en amont et ici)."""
        ...

    def stop(self) -> None: ...
