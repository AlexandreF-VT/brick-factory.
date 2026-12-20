"""Adaptateurs d'imprimante, isolés derrière une interface commune.

Phase P6 : adaptateur simulé (``simulated``) pour tester sans matériel.
Phase H1 : adaptateur LAN pour la X2D (mode LAN + développeur, MQTT signé sur
le port 8883 et FTPS sur le port 990, base bambulabs_api), repli Bambu Connect.

Règle absolue : aucun adaptateur ne démarre une impression sans jeton de
validation créé par une action d'Alexandre (voir ``project``). Pas d'extraction
de clé Bambu ni de contournement de l'autorisation officielle.
"""

from brick_factory.printer.base import PrinterAdapter, PrinterState, PrinterStatus
from brick_factory.printer.simulated import SimulatedPrinter

__all__ = ["PrinterAdapter", "PrinterState", "PrinterStatus", "SimulatedPrinter"]
