"""Erreurs destinées à l'utilisateur : le message, en français, est montré tel quel."""

from __future__ import annotations


class BrickFactoryError(Exception):
    """Demande impossible (pièce, couleur ou projet inconnu, version modifiée…)."""


class NotFoundError(BrickFactoryError):
    """La chose demandée n'existe pas."""


class NoModelError(NotFoundError):
    """Set dont aucun modèle 3D n'est connu : sa notice ne peut pas être calculée."""

    def __init__(self, message: str, set_number: str) -> None:
        super().__init__(message)
        self.set_number = set_number


class ApprovalError(BrickFactoryError):
    """Validation refusée ou périmée."""
