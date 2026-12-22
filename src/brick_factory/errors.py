"""Erreurs destinées à l'utilisateur : le message, en français, est montré tel quel."""

from __future__ import annotations


class BrickFactoryError(Exception):
    """Demande impossible (pièce, couleur ou projet inconnu, version modifiée…)."""


class NotFoundError(BrickFactoryError):
    """La chose demandée n'existe pas."""


class ApprovalError(BrickFactoryError):
    """Validation refusée ou périmée."""
