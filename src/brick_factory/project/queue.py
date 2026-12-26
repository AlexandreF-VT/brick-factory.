"""File d'impression, bobines et plateaux restants : ce qu'il reste à faire pour finir un set.

La file ne lance jamais rien toute seule, sauf un départ de nuit programmé par Alexandre
(:mod:`brick_factory.project.night`). Entre deux plateaux il faut vider l'imprimante, et
chaque plateau garde sa propre validation, faite par Alexandre avec son code. Elle dit
seulement ce qui vient ensuite, et ce qui manque pour pouvoir le lancer.
"""

from __future__ import annotations

import itertools
from collections.abc import Sequence
from dataclasses import asdict
from typing import Any

from brick_factory.errors import BrickFactoryError
from brick_factory.fabrication import build as fabrication
from brick_factory.fabrication.planning import NOT_BRICKS, FabricationPlan, Plate
from brick_factory.fabrication.profiles import load_filament
from brick_factory.fabrication.shopping import Need, current_catalog, shopping_list
from brick_factory.geometry.fabrication import resolve
from brick_factory.parts.colors import palette, resolve_color
from brick_factory.printer.base import PrinterState
from brick_factory.project import costs
from brick_factory.project.costs import Pricing
from brick_factory.project.prints import PrintDesk, _add, filament_stock
from brick_factory.project.store import Store, _iso, _now

SETUP_S = 900
"""Chauffe, refroidissement et vidage du plateau, comptés entre deux impressions."""

_SCHEMA = """
CREATE TABLE IF NOT EXISTS print_queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    plate INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    after_print INTEGER NOT NULL,
    position INTEGER NOT NULL,
    added_at TEXT NOT NULL
);
"""


class PrintQueue:
    def __init__(self, store: Store, desk: PrintDesk | None = None) -> None:
        self.store = store
        self.desk = desk or PrintDesk(store)
        with store._db() as db:
            db.executescript(_SCHEMA)

    # --- Changer la file ------------------------------------------------------

    def add(self, project: str, version: int | None = None, plates: Sequence[int] = ()) -> int:
        """Ajoute des plateaux ; sans numéro, tous ceux qui n'ont pas encore été imprimés."""
        self.desk.sync()
        target = self.store.version(project, version)
        plan = fabrication.require(self.store, target)
        chosen = (
            [plan.plate(n) for n in dict.fromkeys(plates)]
            if plates
            else [p for p in plan.plates if not self.desk.done(plan, p.number)]
        )
        colors = {e["id"]: e["color_code"] for e in self.entries()}
        with self.store._db() as db:
            db.execute("BEGIN IMMEDIATE")
            queued = {
                row["plate"]
                for row in db.execute(
                    "SELECT plate FROM print_queue WHERE project_id = ? AND version = ? ",
                    (plan.project, plan.version),
                )
            }
            running = {
                row["plate"]
                for row in db.execute(
                    "SELECT plate FROM prints WHERE project_id = ? AND version = ? "
                    "AND result = 'running'",
                    (plan.project, plan.version),
                )
            }
            # Tout un set : ne pas remettre ce qui s'imprime déjà.
            busy = queued if plates else queued | running
            new = [p for p in chosen if p.number not in busy]
            last = db.execute("SELECT COALESCE(MAX(id), 0) AS n FROM prints").fetchone()["n"]
            for plate in new:
                place = self._place(db, colors, plate.color_code)
                added = db.execute(
                    "INSERT INTO print_queue (project_id, version, plate, sha256, after_print, "
                    "position, added_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        plan.project, plan.version, plate.number, plate.sha256, last, place,
                        _iso(_now()),
                    ),
                )  # fmt: skip
                colors[int(added.lastrowid or 0)] = plate.color_code
        return len(new)

    @staticmethod
    def _place(db: Any, colors: dict[int, int | None], color: int) -> int:
        """Place d'un nouveau plateau : derrière le dernier de sa couleur, sinon à la fin."""
        rows = db.execute("SELECT id, position FROM print_queue ORDER BY position, id").fetchall()
        same = [r["position"] for r in rows if colors.get(r["id"]) == color]
        place: int = (same or [r["position"] for r in rows] or [0])[-1] + 1
        db.execute("UPDATE print_queue SET position = position + 1 WHERE position >= ?", (place,))
        return place

    def remove(self, entries: Sequence[int]) -> None:
        with self.store._db() as db:
            db.executemany("DELETE FROM print_queue WHERE id = ?", [(i,) for i in entries])

    def withdraw(self, project: str) -> None:
        """Projet supprimé : ses plateaux quittent la file, ses validations sont retirées."""
        with self.store._db() as db:
            db.execute("DELETE FROM print_queue WHERE project_id = ?", (project,))
        self.desk.withdraw(project)

    def reorder(self, entries: Sequence[int]) -> None:
        """Nouvel ordre ; les plateaux non cités restent à la suite, dans leur ordre."""
        with self.store._db() as db:
            db.execute("BEGIN IMMEDIATE")
            known = [r["id"] for r in db.execute("SELECT id FROM print_queue ORDER BY position")]
            if unknown := set(entries) - set(known):
                raise BrickFactoryError(f"absents de la file : {sorted(unknown)}")
            first = list(dict.fromkeys(entries))
            order = first + [i for i in known if i not in first]
            db.executemany(
                "UPDATE print_queue SET position = ? WHERE id = ?",
                [(place, i) for place, i in enumerate(order, start=1)],
            )

    def group_by_color(self) -> None:
        """Rapproche les plateaux d'une même couleur, en commençant par la bobine en place."""
        entries = self.entries()
        colors = list(dict.fromkeys(e["color_code"] for e in entries))
        if (loaded := self.desk.loaded_color()) in colors:
            colors.remove(loaded)
            colors.insert(0, loaded)
        entries.sort(key=lambda e: colors.index(e["color_code"]))
        self.reorder([e["id"] for e in entries])

    def send(self, entry: int, bed_is_clear: bool) -> dict[str, Any]:
        """Lance ce plateau. Tous les contrôles de ``PrintDesk.send`` s'appliquent."""
        with self.store._db() as db:
            row = db.execute("SELECT * FROM print_queue WHERE id = ?", (entry,)).fetchone()
        if row is None:
            raise BrickFactoryError("ce plateau n'est plus dans la file")
        plan = fabrication.require(
            self.store, self.store.version(row["project_id"], row["version"])
        )
        if plan.plate(row["plate"]).sha256 != row["sha256"]:
            raise BrickFactoryError("ce plateau a été refait : le retirer de la file et l'ajouter")
        return self.desk.send(plan, row["plate"], bed_is_clear)

    # --- Lire la file ---------------------------------------------------------

    def _prune(self) -> None:
        """Retire ce qui a été imprimé avec succès depuis son ajout."""
        with self.store._db() as db:
            db.execute(
                "DELETE FROM print_queue WHERE EXISTS (SELECT 1 FROM prints p WHERE "
                "p.project_id = print_queue.project_id AND p.version = print_queue.version "
                "AND p.plate = print_queue.plate AND p.id > print_queue.after_print "
                "AND p.result = 'done' AND p.printer = ?)",
                (self.desk.printer.name,),
            )

    def entries(self) -> list[dict[str, Any]]:
        """Plateaux de la file, dans l'ordre, avec ce qui manque à chacun.

        ``state`` : printing, ready, to_approve, unsliced, ou changed (plateau refait).
        """
        self.desk.sync()
        self._prune()
        with self.store._db() as db:
            rows = db.execute("SELECT * FROM print_queue ORDER BY position, id").fetchall()
        plans: dict[tuple[str, int], FabricationPlan | None] = {}
        names = {p.id: p.name for p in self.store.projects()}
        result = []
        for row in rows:
            key = (row["project_id"], row["version"])
            if key not in plans:
                try:
                    plans[key] = fabrication.load(self.store, self.store.version(*key))
                except BrickFactoryError:
                    plans[key] = None
            plan = plans[key]
            plate = _same_plate(plan, row["plate"], row["sha256"])
            line: dict[str, Any] = {
                "id": row["id"],
                "project": row["project_id"],
                "name": names.get(row["project_id"], row["project_id"]),
                "version": row["version"],
                "plate": row["plate"],
                "color": None,
                "color_code": None,
                "color_value": None,
                "pieces": 0,
                "grams": 0.0,
                "seconds": None,
                "failed": False,
                "slicing": False,
                "error": "",
                "state": "changed",
            }
            if plan is not None and plate is not None:
                last = self._last_result(row)
                line |= _facts(plan, plate)
                line["failed"] = last == "failed"
                if last == "running":
                    line["state"] = "printing"
                elif plate.sliced is None:
                    line["state"] = "unsliced"
                    work = fabrication.work_state(self.store, self.store.version(*key))
                    line["slicing"] = work is not None and work["status"] == "running"
                    line["error"] = plate.error or (work or {}).get("error", "")
                else:
                    status = self.desk.approval_status(plan, plate)["status"]
                    line["state"] = "ready" if status == "valid" else "to_approve"
            result.append(line)
        return result

    def _last_result(self, row: Any) -> str | None:
        with self.store._db() as db:
            found = db.execute(
                "SELECT result FROM prints WHERE project_id = ? AND version = ? AND plate = ? "
                "AND id > ? AND printer = ? ORDER BY id DESC LIMIT 1",
                (
                    row["project_id"], row["version"], row["plate"], row["after_print"],
                    self.desk.printer.name,
                ),
            ).fetchone()  # fmt: skip
        return str(found["result"]) if found else None


def _same_plate(plan: FabricationPlan | None, number: int, sha256: str) -> Plate | None:
    for plate in plan.plates if plan else ():
        if plate.number == number and plate.sha256 == sha256:
            return plate
    return None


def _facts(plan: FabricationPlan, plate: Plate) -> dict[str, Any]:
    density = load_filament(plan.options.filament).density_g_cm3
    return {
        "color": plate.color_name,
        "color_code": plate.color_code,
        "color_value": plate.color_value,
        "pieces": len(plate.items),
        "grams": fabrication.grams(plate, density),
        "seconds": plate.sliced.seconds if plate.sliced else None,
    }


def _spool_changes(entries: list[dict[str, Any]], loaded: int | None) -> dict[str, int]:
    """Changements de bobine dans l'ordre actuel, et au mieux."""
    colors = [e["color_code"] for e in entries if e["color_code"] is not None]
    order = colors if loaded is None else [loaded, *colors]
    return {
        "now": sum(a != b for a, b in itertools.pairwise(order)),
        "best": max(0, len(set(order)) - 1),
    }


def add_filament(store: Store, color: str | int, grams: float) -> None:
    """Ajoute (ou retire, si négatif) des grammes à la bobine d'une couleur."""
    PrintDesk(store)  # crée les tables au besoin
    with store._db() as db:
        code = resolve_color(color).code
        _add(db, "filament", "", code, grams)
        store._log(db, "filament_added", color=code, grams=grams)


def overview(store: Store) -> dict[str, Any]:
    """Imprimante, file, bobines et plateaux restants, en un seul état."""
    from brick_factory.project import alerts, night, preferences, quality

    desk = PrintDesk(store)
    queue = PrintQueue(store, desk)
    entries = queue.entries()
    pricing = Pricing(store)
    loaded = desk.loaded_color()
    ratings = quality.ratings(store)
    status = desk.sync()
    sets = _projects(store, desk, pricing)
    waiting = [e for e in entries if e["state"] != "printing"]
    names = store.names()
    return {
        "printer": {**asdict(status), "current": _current(store, desk, status.state)},
        "queue": entries,
        "queue_seconds": sum((e["seconds"] or 0) + SETUP_S for e in waiting),
        "queue_complete": all(e["seconds"] is not None for e in waiting),
        "filament": _filament(store, waiting, sets),
        "projects": sets,
        "history": [
            {
                **h,
                "name": names.get(h["project"], h["project"]),
                "rating": ratings.get(h["id"]),
            }
            for h in desk.history(12)
        ],
        "spool_changes": _spool_changes(entries, loaded),
        "night": night.overview(store, waiting, status.remaining_s or 0, loaded),
        "alerts": alerts.describe(store),
        "quality": quality.summary(store),
        "preferences": preferences.load(store).model_dump(mode="json"),
    }


def _current(store: Store, desk: PrintDesk, state: PrinterState) -> dict[str, Any] | None:
    """Plateau que l'imprimante tient en ce moment, imprimé ou en cours."""
    if state in (PrinterState.IDLE, PrinterState.OFFLINE):
        return None
    last = next((h for h in desk.history(1) if h["printer"] == desk.printer.name), None)
    if last is None:
        return None
    names = store.names()
    return {**last, "name": names.get(last["project"], last["project"])}


def _projects(store: Store, desk: PrintDesk, pricing: Pricing) -> list[dict[str, Any]]:
    """Avancement de chaque projet, sur sa dernière version qui a des plateaux."""
    result = []
    for project in store.projects():
        for version in reversed(store.versions(project.id)):
            if (plan := fabrication.load(store, version)) is not None:
                break
        else:
            continue
        left = [p for p in plan.plates if not desk.done(plan, p.number)]
        facts = [{"number": p.number, **_facts(plan, p)} for p in left]
        result.append(
            {
                "project": project.id,
                "name": project.name,
                "version": plan.version,
                "calibration": fabrication.is_coupons(store, version),
                "plates": len(plan.plates),
                "done": len(plan.plates) - len(left),
                "left": facts,
                "seconds_left": sum(f["seconds"] or 0 for f in facts),
                "sliced": all(f["seconds"] is not None for f in facts),
                "grams_left": round(sum(f["grams"] for f in facts), 1),
                "cost": costs.for_plan(store, plan, pricing),
                "outdated": bool(left) and _outdated(store, plan),
            }
        )
    return result


def _outdated(store: Store, plan: FabricationPlan) -> bool:
    """Plateaux préparés avant le dernier changement d'emboîtement (calibration ou notes)."""
    from brick_factory.project import quality

    if plan.fabrication is None or plan.plates[0].items[0].part.startswith(NOT_BRICKS):
        return False
    try:
        profile = fabrication.calibration_for(
            store, plan.options.model_copy(update={"calibration": None})
        )
    except BrickFactoryError:
        return False
    if profile is None:
        if plan.options.calibration not in (None, fabrication.NO_CALIBRATION):
            return True
        base = resolve(filament=plan.options.filament)
    else:
        base = profile.fabrication
    return quality.tuned_fit(store, base)[0] != plan.fabrication


def _filament(
    store: Store, waiting: list[dict[str, Any]], sets: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Par couleur : ce qui est en stock, ce que demande la file, et tous les sets ouverts."""
    stock = filament_stock(store)
    queue: dict[int, float] = {}
    for entry in waiting:
        if entry["color_code"] is not None:
            queue[entry["color_code"]] = queue.get(entry["color_code"], 0) + entry["grams"]
    total: dict[int, float] = {}
    shown: dict[int, tuple[str, str]] = {}
    for one in sets:
        for plate in one["left"]:
            total[plate["color_code"]] = total.get(plate["color_code"], 0) + plate["grams"]
            shown[plate["color_code"]] = (plate["color"], plate["color_value"])
    for entry in waiting:
        if entry["color_code"] is not None:
            shown.setdefault(entry["color_code"], (entry["color"], entry["color_value"]))
    known = palette()
    catalog = current_catalog(store)
    lines = []
    for code in {*stock, *total, *queue}:
        color = known.get(code)
        name, value = shown.get(code) or (
            (color.name, color.value) if color else (f"couleur {code}", "#888888")
        )
        have = stock.get(code, 0.0)
        need = max(total.get(code, 0.0), queue.get(code, 0.0))
        lines.append(
            {
                "color": name,
                "color_code": code,
                "color_value": value,
                "stock": round(have),
                "queue": round(queue.get(code, 0.0)),
                "all": round(need),
                "missing_queue": max(0, round(queue.get(code, 0.0) - have)),
                "missing": max(0, round(need - have)),
                "buy": shopping_list([Need(name, code, value, need)], stock, catalog)["lines"][0],
            }
        )
    return sorted(lines, key=lambda line: (-line["missing_queue"], -line["all"], line["color"]))
