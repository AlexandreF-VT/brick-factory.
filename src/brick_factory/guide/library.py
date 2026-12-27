"""Bibliothèque : tous les projets, et où en est chacun."""

from __future__ import annotations

from typing import Any

from brick_factory import shapes
from brick_factory.errors import BrickFactoryError
from brick_factory.fabrication import build as fabrication
from brick_factory.guide.journey import listing
from brick_factory.guide.tags import all_tags
from brick_factory.instructions import build as notices
from brick_factory.project.prints import PrintDesk
from brick_factory.project.store import Project, Store, Version, _iso, _now
from brick_factory.sources import manuals
from brick_factory.sources.set_import import load_check

_SCHEMA = """
CREATE TABLE IF NOT EXISTS project_marks (
    project_id TEXT PRIMARY KEY,
    built_at TEXT NOT NULL
);
"""

#: Projets créés par la calibration (P10), rangés à part.
CALIBRATION = "calibration-"


def set_built(store: Store, project: str, built: bool) -> None:
    """Note qu'Alexandre a monté le modèle, ou l'oublie. Lui seul peut le savoir."""
    found = store.project(project)
    with store._db() as db:
        db.executescript(_SCHEMA)
        db.execute("DELETE FROM project_marks WHERE project_id = ?", (found.id,))
        if built:
            db.execute("INSERT INTO project_marks VALUES (?, ?)", (found.id, _iso(_now())))
        store._log(db, "built" if built else "not_built", project=found.id)


def built_projects(store: Store) -> dict[str, str]:
    """Projets montés, et depuis quand."""
    with store._db() as db:
        db.executescript(_SCHEMA)
        return {r["project_id"]: r["built_at"] for r in db.execute("SELECT * FROM project_marks")}


def shelf(store: Store) -> list[dict[str, Any]]:
    """Tous les projets, le plus récemment modifié d'abord."""
    built, tags, desk = built_projects(store), all_tags(store), PrintDesk(store)
    open_journeys = {j.owner: j for j in listing(store.settings) if j.owner and j.current}
    rows = []
    for project in store.projects():
        journey = open_journeys.get(project.id)
        step = journey.current if journey else None
        rows.append(
            {
                **_entry(store, desk, project, built.get(project.id)),
                "tags": tags.get(project.id, []),
                "journey": journey.id if journey else None,
                "preparing": step is not None and step.state in ("todo", "running"),
            }
        )
    return rows


def _entry(store: Store, desk: PrintDesk, project: Project, built: str | None) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "id": project.id,
        "name": project.name,
        "calibration": project.id.startswith(CALIBRATION),
        "shape": False,
        "version": project.latest,
        "changed_at": project.created_at,
        "bricks": 0,
        "built_at": built,
        "notice": None,
        "plates": None,
        "problem": "",
    }
    if project.latest == 0:
        return {**entry, "stage": "empty"}
    version = store.version(project.id)
    entry |= {"changed_at": version.created_at, "bricks": version.bricks}
    if shapes.is_shape(store, version):
        entry |= {"shape": True, "name": shapes.name_of(project)}
    try:
        entry["notice"] = _notice(store, version)
        entry["plates"] = _plates(store, desk, version)
    except (BrickFactoryError, OSError, ValueError) as error:
        entry["problem"] = str(error)  # un projet abîmé ne cache pas les autres
    return {**entry, "stage": _stage(entry)}


def _notice(store: Store, version: Version) -> dict[str, Any] | None:
    found = notices.load(store, version)
    if found is not None:
        url = f"/api/projects/{version.project_id}/versions/{version.number}/instructions.pdf"
        return {"origin": "computed", "steps": found.steps, "urls": [url]}
    check = load_check(store, version)
    if check is None:
        return None
    manual = manuals.saved(store.settings, check.set_number)
    if manual is None or not manuals.is_complete(store.settings, manual):
        return None
    urls = [f"/api/manuals/{manual.set_number}/{n + 1}" for n in range(len(manual.booklets))]
    return {"origin": manual.source, "steps": None, "urls": urls}


def _plates(store: Store, desk: PrintDesk, version: Version) -> dict[str, Any] | None:
    plan = fabrication.load(store, version)
    if plan is None or not plan.plates:
        return None
    left = [p for p in plan.plates if not desk.done(plan, p.number)]
    return {
        "count": len(plan.plates),
        "sliced": sum(p.sliced is not None for p in plan.plates),
        "printed": len(plan.plates) - len(left),
        "approved": sum(desk.approval_status(plan, p)["status"] == "valid" for p in left),
        "next": left[0].number if left else None,
        "simulated": desk.printer.name == "simulated",
    }


def _stage(entry: dict[str, Any]) -> str:
    """Où en est le projet : la première chose qui reste à faire."""
    plates = entry["plates"]
    if entry["built_at"]:
        return "built"
    if plates is None:
        return "model"
    if plates["printed"] == plates["count"]:
        return "printed"
    if plates["sliced"] < plates["count"]:
        return "plates"
    if plates["approved"]:
        return "ready"
    return "printing" if plates["printed"] else "to_approve"
