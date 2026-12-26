"""Coût d'un modèle : le filament et l'électricité, sans le port ni les ratés."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from brick_factory.fabrication import shopping
from brick_factory.fabrication.profiles import load_filament
from brick_factory.project import preferences
from brick_factory.project.store import Store

if TYPE_CHECKING:
    from brick_factory.fabrication.planning import FabricationPlan, Plate


class Pricing:
    """Prix du moment, lus une seule fois pour toute une page."""

    def __init__(self, store: Store) -> None:
        self.preferences = preferences.load(store)
        self._catalog = shopping.current_catalog(store)
        self._per_kg: dict[int, float] = {}

    def per_kg(self, color: int) -> float:
        if self.preferences.filament_price is not None:
            return self.preferences.filament_price
        if color not in self._per_kg:
            self._per_kg[color] = shopping.price_per_kg(color, self._catalog)
        return self._per_kg[color]

    def plate(self, color: int, grams: float, seconds: int | None) -> dict[str, float | None]:
        """``electricity`` vide tant que le plateau n'est pas découpé : durée inconnue."""
        power = self.preferences.watts / 1000 * self.preferences.kwh_price
        return {
            "filament": grams / 1000 * self.per_kg(color),
            "electricity": None if seconds is None else seconds / 3600 * power,
        }

    def total(self, plates: Iterable[tuple[int, float, int | None]]) -> dict[str, Any]:
        """``plates`` : (couleur, grammes, secondes). ``complete`` : toutes les durées connues."""
        costs = [self.plate(*plate) for plate in plates]
        filament = sum(c["filament"] or 0.0 for c in costs)
        electricity = sum(c["electricity"] or 0.0 for c in costs)
        return {
            "filament": round(filament, 2),
            "electricity": round(electricity, 2),
            "total": round(filament + electricity, 2),
            "complete": all(c["electricity"] is not None for c in costs),
        }


def _facts(plate: Plate, density: float) -> tuple[int, float, int | None]:
    from brick_factory.fabrication.build import grams

    seconds = plate.sliced.seconds if plate.sliced else None
    return plate.color_code, grams(plate, density), seconds


def for_plan(store: Store, plan: FabricationPlan, pricing: Pricing | None = None) -> dict[str, Any]:
    """Coût de tous les plateaux du modèle, imprimés ou non."""
    pricing = pricing or Pricing(store)
    density = load_filament(plan.options.filament).density_g_cm3
    return pricing.total(_facts(plate, density) for plate in plan.plates)


def for_plate(pricing: Pricing, plate: Plate, density: float) -> dict[str, Any]:
    return pricing.total([_facts(plate, density)])


def describe(cost: dict[str, Any]) -> str:
    def euros(value: float) -> str:
        return f"{value:.2f} €".replace(".", ",")

    if not cost["complete"]:
        return (
            f"environ {euros(cost['filament'])} de filament ; électricité connue une fois tous "
            "les plateaux découpés"
        )
    return (
        f"environ {euros(cost['total'])} ({euros(cost['filament'])} de filament, "
        f"{euros(cost['electricity'])} d'électricité)"
    )
