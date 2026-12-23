"""Adaptateurs d'imprimante, isolés derrière une interface commune.

``simulated`` teste toute la chaîne sans matériel (P6). ``lan`` parlera à la X2D (H1) :
mode LAN + développeur, repli Bambu Connect.

Règle absolue : aucun adaptateur ne démarre une impression sans validation signée par le
code d'Alexandre (``project/signing.py``). Pas d'extraction de clé Bambu ni de
contournement de l'autorisation officielle.
"""

from brick_factory.config import Settings
from brick_factory.errors import BrickFactoryError
from brick_factory.printer.base import (
    PrintApproval,
    PrinterAdapter,
    PrinterState,
    PrinterStatus,
    check_approval,
)
from brick_factory.printer.lan import LanPrinter
from brick_factory.printer.simulated import SimulatedPrinter

__all__ = [
    "LanPrinter",
    "PrintApproval",
    "PrinterAdapter",
    "PrinterState",
    "PrinterStatus",
    "SimulatedPrinter",
    "check_approval",
    "get_printer",
]


def get_printer(settings: Settings) -> PrinterAdapter:
    """Imprimante choisie dans les réglages (``BRICK_FACTORY_PRINTER_ADAPTER``)."""
    if settings.printer_adapter == SimulatedPrinter.name:
        return SimulatedPrinter(settings)
    if settings.printer_adapter == LanPrinter.name:
        return LanPrinter(settings)
    raise BrickFactoryError(f"imprimante inconnue : {settings.printer_adapter}")
