"""Suivi de la qualité : une note par impression, et des réglages qui s'affinent seuls.

Les réglages sont **recalculés** depuis toutes les notes, dans l'ordre des impressions :
corriger une note corrige le réglage. Trois règles évitent de courir après le hasard :

- un défaut doit être vu sur deux impressions, ou sur une impression ratée ;
- une note ne compte que si le plateau employait les réglages actuels : noter d'un coup cinq
  anciens plateaux ne corrige qu'une fois ;
- chaque réglage a deux crans au plus, dans les limites de l'ABS.

Seules les impressions réelles comptent. Un réglage affiné sert aux plateaux découpés ensuite ;
un plateau déjà découpé, donc sa validation, ne change jamais.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Literal, get_args

from pydantic import BaseModel, Field

from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.geometry.fabrication import FabricationParams
from brick_factory.project import preferences
from brick_factory.project.prints import PrintDesk
from brick_factory.project.store import Store, _iso, _now

Defect = Literal["decolle", "fendu", "fils", "fragile"]
Fit = Literal["trop_lache", "un_peu_lache", "parfait", "un_peu_serre", "trop_serre"]
_FEEL = {name: level - 2 for level, name in enumerate(get_args(Fit))}

EVIDENCE = 2
"""Deux impressions avec ce défaut, ou une seule si elle a échoué."""
FIT_STEP_MM = 0.01
FIT_LIMIT = 5
"""Au-delà de 0,05 mm, une plaque de calibration M1 est plus sûre."""
_CLUTCH = ("stud", "tube", "pin", "rib")
_RESET = "quality_reset"


@dataclass(frozen=True, slots=True)
class Remedy:
    label: str
    told: tuple[str, ...]
    process: tuple[dict[str, str | int | float], ...] = ()
    filament: tuple[dict[str, str | int | float], ...] = ()


_BRIM: dict[str, str | int | float] = {"brim_type": "outer_only", "brim_width": 5}

#: Chaque défaut a son réglage à lui, pour que deux corrections ne se contredisent pas.
#: Départ (Bambu ABS, X2D) : buse 270 °C, plateau 90 °C, ventilation 60 %, 3 parois.
REMEDIES: dict[str, Remedy] = {
    "decolle": Remedy(
        "Pièce décollée ou coins relevés",
        ("bordure de 5 mm autour des pièces", "bordure de 5 mm et plateau à 95 °C"),
        process=(_BRIM, _BRIM),
        filament=({}, {"textured_plate_temp": 95, "textured_plate_temp_initial_layer": 95}),
    ),
    "fendu": Remedy(
        "Couches fendues",
        ("ventilation réduite à 40 %", "ventilation réduite à 20 %"),
        filament=(
            {"fan_max_speed": 40, "overhang_fan_speed": 60},
            {"fan_max_speed": 20, "overhang_fan_speed": 40},
        ),
    ),
    "fils": Remedy(
        "Fils entre les pièces",
        ("buse à 265 °C", "buse à 260 °C"),
        filament=({"nozzle_temperature": 265}, {"nozzle_temperature": 260}),
    ),
    "fragile": Remedy(
        "Pièces fragiles",
        ("4 parois au lieu de 3", "5 parois au lieu de 3"),
        process=({"wall_loops": 4}, {"wall_loops": 5}),
    ),
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS print_ratings (
    print_id INTEGER PRIMARY KEY,
    score INTEGER NOT NULL,
    defects TEXT NOT NULL,
    fit TEXT,
    note TEXT NOT NULL,
    at TEXT NOT NULL
);
"""


class PrintRating(BaseModel):
    """Avis d'Alexandre sur une impression terminée."""

    score: int = Field(ge=1, le=5, description="1 : ratée, 5 : parfaite")
    defects: list[Defect] = Field(default_factory=list)
    fit: Fit | None = Field(None, description="Emboîtement avec une vraie LEGO, s'il l'a essayé")
    note: str = Field("", max_length=300)


@dataclass(slots=True)
class Tuning:
    levels: dict[str, int] = field(default_factory=dict)
    """Cran de chaque défaut (absent : réglage de départ)."""
    fits: dict[str, int] = field(default_factory=dict)
    """Correction d'emboîtement, en crans de 0,01 mm, pour chaque réglage de départ."""

    def process(self) -> dict[str, str | int | float]:
        return self._changes("process")

    def filament(self) -> dict[str, str | int | float]:
        return self._changes("filament")

    def _changes(self, kind: str) -> dict[str, str | int | float]:
        found: dict[str, str | int | float] = {}
        for defect, level in self.levels.items():
            steps = getattr(REMEDIES[defect], kind)
            if steps:
                found |= steps[level - 1]
        return found


def rate(store: Store, print_id: int, rating: PrintRating | None) -> None:
    """Note une impression terminée ; ``None`` efface la note."""
    PrintDesk(store).sync()
    with store._db() as db:
        db.executescript(_SCHEMA)
        row = db.execute("SELECT result FROM prints WHERE id = ?", (print_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"impression inconnue : {print_id}")
        if row["result"] == "running":
            raise BrickFactoryError("impression encore en cours : la noter une fois finie")
        db.execute("DELETE FROM print_ratings WHERE print_id = ?", (print_id,))
        if rating is not None:
            db.execute(
                "INSERT INTO print_ratings VALUES (?, ?, ?, ?, ?, ?)",
                (
                    print_id, rating.score, json.dumps(sorted(set(rating.defects))), rating.fit,
                    rating.note.strip(), _iso(_now()),
                ),
            )  # fmt: skip
        store._log(db, "print_rated", print=print_id, score=rating.score if rating else None)


def ratings(store: Store) -> dict[int, dict[str, Any]]:
    with store._db() as db:
        db.executescript(_SCHEMA)
        rows = db.execute("SELECT * FROM print_ratings").fetchall()
    return {
        row["print_id"]: {
            "score": row["score"],
            "defects": json.loads(row["defects"]),
            "fit": row["fit"],
            "note": row["note"],
        }
        for row in rows
    }


def reset(store: Store) -> None:
    """Revient aux réglages de départ : les notes restent, mais ne corrigent plus rien."""
    PrintDesk(store)
    with store._db() as db:
        last = db.execute("SELECT COALESCE(MAX(id), 0) AS n FROM prints").fetchone()["n"]
    preferences.write_state(store, _RESET, last)


def tuning(store: Store) -> Tuning:
    """Rejoue toutes les notes des impressions réelles, dans l'ordre."""
    PrintDesk(store)  # crée les tables au besoin
    start = preferences.read_state(store, _RESET) or 0
    with store._db() as db:
        db.executescript(_SCHEMA)
        rows = db.execute(
            "SELECT p.result, r.defects, r.fit, f.tuning, f.fit_base, f.fit_level "
            "FROM print_ratings r JOIN prints p ON p.id = r.print_id "
            "JOIN print_facts f ON f.print_id = p.id "
            "WHERE p.printer != 'simulated' AND p.id > ? ORDER BY p.id",
            (start,),
        ).fetchall()
    result = Tuning()
    seen: dict[str, int] = {}
    felt: dict[str, int] = {}
    for row in rows:
        used = json.loads(row["tuning"])
        for defect in json.loads(row["defects"]):
            level = result.levels.get(defect, 0)
            if defect not in REMEDIES or used.get(defect, 0) != level:
                continue
            seen[defect] = seen.get(defect, 0) + (EVIDENCE if row["result"] == "failed" else 1)
            if seen[defect] >= EVIDENCE and level < len(REMEDIES[defect].told):
                result.levels[defect] = level + 1
                seen[defect] = 0
        base, level = row["fit_base"], result.fits.get(row["fit_base"], 0)
        if row["fit"] is None or not base or row["fit_level"] != level:
            continue
        feel = _FEEL[row["fit"]]
        felt[base] = felt.get(base, 0) + feel if feel else 0
        if abs(felt[base]) >= EVIDENCE:
            step = -1 if felt[base] > 0 else 1  # trop serré : moins de matière
            result.fits[base] = max(-FIT_LIMIT, min(FIT_LIMIT, level + step))
            felt[base] = 0
    return result


def fit_base(fab: FabricationParams) -> str:
    """Empreinte des réglages d'emboîtement : une nouvelle calibration repart de zéro."""
    values = fab.model_dump(exclude={"source"})
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()[:16]


def tuned_fit(store: Store, fab: FabricationParams) -> tuple[FabricationParams, int]:
    """Réglages d'emboîtement corrigés par les notes, et le nombre de crans."""
    level = tuning(store).fits.get(fit_base(fab), 0)
    if not level:
        return fab, 0
    offsets = fab.offsets.model_dump()
    return fab.with_offsets(
        **{name: round(offsets[name] + level * FIT_STEP_MM, 4) for name in _CLUTCH}
    ), level


def summary(store: Store) -> dict[str, Any]:
    """Notes réelles, réussite, et réglages affinés en service."""
    from brick_factory.fabrication import build as fabrication
    from brick_factory.fabrication.planning import Options
    from brick_factory.geometry.fabrication import resolve

    known, found = ratings(store), tuning(store)
    with store._db() as db:
        real = db.execute(
            "SELECT id, result FROM prints WHERE printer != 'simulated' AND result != 'running' "
            "ORDER BY id DESC LIMIT 20"
        ).fetchall()
    scores = [known[row["id"]]["score"] for row in real if row["id"] in known]
    changes = [
        {"defect": REMEDIES[defect].label, "setting": REMEDIES[defect].told[level - 1]}
        for defect, level in found.levels.items()
    ]
    try:
        profile = fabrication.calibration_for(store, Options())
        base = profile.fabrication if profile else resolve()
        level = found.fits.get(fit_base(base), 0)
    except BrickFactoryError:
        level = 0
    if level:
        amount = f"{abs(level) * FIT_STEP_MM:.2f}".replace(".", ",")
        changes.append(
            {
                "defect": "Emboîtement trop lâche" if level > 0 else "Emboîtement trop serré",
                "setting": f"tenons et tubes {'plus' if level > 0 else 'moins'} serrés "
                f"de {amount} mm",
            }
        )
    return {
        "prints": len(real),
        "done": sum(row["result"] == "done" for row in real),
        "rated": len(scores),
        "average": round(sum(scores) / len(scores), 1) if scores else None,
        "changes": changes,
        "defects": [{"id": name, "label": remedy.label} for name, remedy in REMEDIES.items()],
    }
