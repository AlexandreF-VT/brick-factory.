"""Statistiques : ce qui a été imprimé, avec quel filament et en combien de temps.

Tout vient de l'historique des impressions. Les impressions simulées sont comptées à part :
elles ne fabriquent rien.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from brick_factory import shapes
from brick_factory.errors import BrickFactoryError
from brick_factory.fabrication import build as fabrication
from brick_factory.fabrication.planning import NOT_BRICKS
from brick_factory.guide import library
from brick_factory.parts.colors import palette
from brick_factory.project.prints import PrintDesk
from brick_factory.project.store import Store

MONTHS = 13


@dataclass(frozen=True, slots=True)
class _Print:
    project: str
    color: int
    done: bool
    pieces: int
    grams: float
    seconds: float
    month: str


def statistics(store: Store) -> dict[str, Any]:
    real, simulated = _prints(store)
    names = store.names()
    shown = {p.id for p in store.projects()}
    return {
        "library": _library(store),
        "real": _summary(real, names, shown),
        "simulated": _summary(simulated, names, shown),
    }


def _library(store: Store) -> dict[str, int]:
    built = library._built(store)
    count = {"projects": 0, "bricks": 0, "shapes": 0, "built": 0}
    for project in store.projects():
        if project.latest == 0 or project.id.startswith(library.CALIBRATION):
            continue
        version = store.version(project.id)
        if shapes.is_shape(store, version):
            count["shapes"] += 1
            continue
        count["projects"] += 1
        count["bricks"] += version.bricks
        count["built"] += project.id in built
    return count


def _prints(store: Store) -> tuple[list[_Print], list[_Print]]:
    """Impressions finies : les vraies, puis les simulées."""
    PrintDesk(store).sync()  # crée les tables, et termine ce qui vient de finir
    planned = _planned(store)
    with store._db() as db:
        rows = db.execute(
            "SELECT p.*, a.content FROM prints p LEFT JOIN print_approvals a "
            "ON a.id = p.approval_id WHERE p.result IN ('done', 'failed') ORDER BY p.id"
        ).fetchall()
    real: list[_Print] = []
    simulated: list[_Print] = []
    for row in rows:
        start = datetime.fromisoformat(row["started_at"])
        end = datetime.fromisoformat(row["ended_at"] or row["started_at"])
        elapsed = max(0.0, (end - start).total_seconds())
        sha256 = json.loads(row["content"]).get("sha256") if row["content"] else None
        # La fin n'est vue qu'au prochain passage de l'app : la durée prévue est plus juste.
        expected = planned.get(str(sha256), elapsed)
        done = row["result"] == "done"
        # Une impression arrêtée a consommé à proportion du temps passé.
        share = 1.0 if done or not expected else min(1.0, elapsed / expected)
        parts = json.loads(row["parts"]) if done else {}
        one = _Print(
            project=row["project_id"],
            color=row["color"],
            done=done,
            pieces=sum(n for part, n in parts.items() if not part.startswith(NOT_BRICKS)),
            grams=row["grams"] * share,
            seconds=expected * share,
            month=f"{start.astimezone():%Y-%m}",
        )
        (simulated if row["printer"] == "simulated" else real).append(one)
    return real, simulated


def _planned(store: Store) -> dict[str, float]:
    """Durée prévue par Bambu Studio, par empreinte de plateau découpé."""
    result: dict[str, float] = {}
    for project in store.projects():
        for version in store.versions(project.id):
            try:
                plan = fabrication.load(store, version)
            except (BrickFactoryError, OSError, ValueError):
                continue
            for plate in plan.plates if plan else ():
                if plate.sliced is not None:
                    result[plate.sliced.sha256] = plate.sliced.seconds
    return result


def _summary(prints: list[_Print], names: dict[str, str], shown: set[str]) -> dict[str, Any]:
    colors = palette()
    by_color: dict[int, list[_Print]] = defaultdict(list)
    by_project: dict[str, list[_Print]] = defaultdict(list)
    by_month: dict[str, list[_Print]] = defaultdict(list)
    for one in prints:
        by_color[one.color].append(one)
        by_project[one.project].append(one)
        by_month[one.month].append(one)
    return {
        **_totals(prints),
        "plates": sum(p.done for p in prints),
        "failed": sum(not p.done for p in prints),
        "colors": _ranked(
            {
                "name": colors[code].name if code in colors else f"couleur {code}",
                "value": colors[code].value if code in colors else "#888888",
                **_totals(some),
            }
            for code, some in by_color.items()
        ),
        "projects": _ranked(
            {
                # Un projet supprimé garde son nom, mais plus de lien.
                "id": project if project in shown else None,
                "name": names.get(project, project).removeprefix(shapes.TITLE),
                **_totals(some),
            }
            for project, some in by_project.items()
        ),
        "months": [{"month": m, **_totals(by_month.get(m, []))} for m in _months(list(by_month))],
    }


def _totals(prints: list[_Print]) -> dict[str, Any]:
    return {
        "pieces": sum(p.pieces for p in prints),
        "grams": round(sum(p.grams for p in prints), 1),
        "seconds": round(sum(p.seconds for p in prints)),
    }


def _ranked(rows: Any) -> list[dict[str, Any]]:
    return sorted(rows, key=lambda r: (-r["grams"], r["name"]))


def _months(used: list[str]) -> list[str]:
    """Du premier mois imprimé à celui-ci, sans trou, treize au plus."""
    if not used:
        return []
    year, month = map(int, max(*used, f"{datetime.now():%Y-%m}").split("-"))
    result: list[str] = []
    while len(result) < MONTHS and (not result or result[-1] > min(used)):
        result.append(f"{year:04d}-{month:02d}")
        year, month = (year, month - 1) if month > 1 else (year - 1, 12)
    return result[::-1]
