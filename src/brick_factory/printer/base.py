"""Interface commune des adaptateurs d'imprimante, et contrôle d'une validation."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from brick_factory.errors import ApprovalError
from brick_factory.project.hashing import file_sha256
from brick_factory.project.signing import ApprovalKey


class PrinterState(StrEnum):
    IDLE = "idle"
    PREPARING = "preparing"
    """Chauffe de la buse, du plateau et de la chambre."""
    PRINTING = "printing"
    PAUSED = "paused"
    FINISHED = "finished"
    """Terminé : les pièces sont encore sur le plateau."""
    ERROR = "error"
    OFFLINE = "offline"

    @property
    def busy(self) -> bool:
        return self in (PrinterState.PREPARING, PrinterState.PRINTING, PrinterState.PAUSED)


@dataclass(frozen=True, slots=True)
class PrinterStatus:
    state: PrinterState
    adapter: str
    job: str | None = None
    progress: float = 0.0
    """Progression de 0 à 1."""
    remaining_s: int | None = None
    nozzle_temp_c: float | None = None
    bed_temp_c: float | None = None
    chamber_temp_c: float | None = None
    errors: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class PrintApproval:
    """Accord d'Alexandre pour imprimer un fichier précis, une fois, sur une imprimante."""

    id: str
    project: str
    version: int
    plate: int
    sha256: str
    """Empreinte du fichier découpé."""
    printer: str
    created_at: str
    expires_at: str
    signature: str = ""

    def payload(self) -> dict[str, Any]:
        data = asdict(self)
        del data["signature"]
        return data


def check_approval(
    approval: PrintApproval | None, key: ApprovalKey, printer: str, sliced: Path
) -> None:
    """Dernier contrôle avant de démarrer. Chaque adaptateur l'appelle lui-même."""
    if approval is None:
        raise ApprovalError("impression refusée : aucune validation d'Alexandre")
    if not key.verify(approval.payload(), approval.signature):
        raise ApprovalError("impression refusée : validation non signée par le code d'Alexandre")
    if approval.printer != printer:
        raise ApprovalError(
            f"impression refusée : validation donnée pour « {approval.printer} », "
            f"pas pour « {printer} »"
        )
    if datetime.fromisoformat(approval.expires_at) <= datetime.now(UTC):
        raise ApprovalError("impression refusée : validation expirée")
    if file_sha256(sliced) != approval.sha256:
        raise ApprovalError("impression refusée : le fichier a changé depuis la validation")


@runtime_checkable
class PrinterAdapter(Protocol):
    """Ce que chaque adaptateur (simulé, LAN X2D, Bambu Connect) doit fournir."""

    name: str

    def status(self) -> PrinterStatus: ...

    def upload(self, sliced_3mf: Path) -> str:
        """Dépose un plateau découpé sur l'imprimante et renvoie son identifiant."""
        ...

    def start(self, remote_id: str, approval: PrintApproval | None, seconds: int) -> None:
        """Démarre l'impression, après :func:`check_approval`. ``seconds`` : durée prévue."""
        ...

    def bed_cleared(self) -> None:
        """Le plateau a été vidé : l'imprimante redevient libre."""
        ...

    def stop(self) -> None: ...
