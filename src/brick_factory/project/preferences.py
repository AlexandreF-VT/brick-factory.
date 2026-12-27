"""Réglages de l'atelier choisis par Alexandre : prix, puissance, heures de nuit."""

from __future__ import annotations

import json
from datetime import time
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from brick_factory.project.store import Store

_KEY = "workshop"


class Preferences(BaseModel):
    model_config = ConfigDict(extra="ignore")

    kwh_price: float = Field(0.2001, ge=0, le=5)
    """€ TTC par kWh. Départ : Tarif Bleu, option Base, 6 kVA, au 1er août 2026."""
    watts: float = Field(450, ge=0, le=3000)
    """Puissance moyenne en ABS. Bambu Lab annonce 250 W en PLA et 550 W en PC pour la X2D,
    rien pour l'ABS : 450 W est une estimation, à remplacer par une mesure à la prise."""
    filament_price: float | None = Field(None, gt=0, le=1000)
    """€ TTC par kg. Vide : prix de l'ABS conseillé pour chaque couleur."""
    bed_time: time = time(22, 30)
    wake_time: time = time(7, 0)


def read_state(store: Store, key: str) -> Any:
    with store._db() as db:
        row = db.execute("SELECT value FROM state WHERE key = ?", (key,)).fetchone()
    return json.loads(row["value"]) if row else None


def write_state(store: Store, key: str, value: Any) -> None:
    """``None`` efface."""
    with store._db() as db:
        db.execute("DELETE FROM state WHERE key = ?", (key,))
        if value is not None:
            db.execute(
                "INSERT INTO state VALUES (?, ?)", (key, json.dumps(value, ensure_ascii=False))
            )


def load(store: Store) -> Preferences:
    try:
        return Preferences.model_validate(read_state(store, _KEY) or {})
    except ValidationError:
        return Preferences()


def save(store: Store, preferences: Preferences) -> None:
    write_state(store, _KEY, preferences.model_dump(mode="json"))
