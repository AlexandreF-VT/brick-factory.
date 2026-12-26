"""Refaire un modèle autrement, à part : variantes, avec mes pièces, qui bouge.

Le calcul prend de quelques secondes à quelques minutes. L'app le lance dans un autre
programme (``bf remix run``) et suit son avancement ; un seul à la fois par projet.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from brick_factory import jobs
from brick_factory.config import Settings
from brick_factory.engine.motion import Mechanism
from brick_factory.errors import BrickFactoryError

if TYPE_CHECKING:
    from brick_factory.project.store import Store
    from brick_factory.sources.ldraw_geometry import LDrawLibrary


class Wish(BaseModel):
    """Ce qu'Alexandre demande depuis la page Modèle."""

    model_config = ConfigDict(extra="forbid")

    action: Literal["variants", "stock", "motion"]
    version: int
    size: int | None = Field(None, ge=6, le=64)
    """Plus grand côté, en tenons ; vide : comme le modèle de départ."""
    take_apart: bool = False
    """« Avec mes pièces » : compter aussi celles des modèles déjà montés."""
    motion: Mechanism | None = None


def _places(settings: Settings, project: str) -> tuple[Path, Path, Path, Path]:
    folder = settings.cache_dir / "remix"
    lock, log, wish, result = (
        folder / f"{project}.{end}" for end in ("lock", "log", "wish.json", "result.json")
    )
    return lock, log, wish, result


def start(store: Store, project: str, wish: Wish) -> dict[str, Any]:
    """Lance le calcul à part. Refusé si un autre tourne déjà pour ce projet."""
    from brick_factory.engine.variants import origin

    version = store.version(project, wish.version)
    origin(store, version)  # une forme d'origine, sinon le dire tout de suite
    if wish.action == "motion" and wish.motion is None:
        raise BrickFactoryError("choisir ce qui doit bouger")
    lock, log, asked, result = _places(store.settings, version.project_id)
    if jobs.is_locked(lock):
        raise BrickFactoryError("un calcul est déjà en cours pour ce projet")
    lock.parent.mkdir(parents=True, exist_ok=True)
    result.unlink(missing_ok=True)
    asked.write_text(wish.model_dump_json(), encoding="utf-8")
    if not jobs.launch(["remix", "run", version.project_id], lock, log, store.settings):
        raise BrickFactoryError("un calcul est déjà en cours pour ce projet")
    return state(store, version.project_id)


def state(store: Store, project: str) -> dict[str, Any]:
    """« idle », « running », « done » (``version``) ou « failed » (``error``)."""
    lock, log, asked, result = _places(store.settings, store.project(project).id)
    # Le verrou d'abord : un calcul qui finit entre les deux lectures a déjà écrit son résultat.
    running = jobs.is_locked(lock)
    if not asked.is_file():
        return {"status": "idle"}
    wish = json.loads(asked.read_text(encoding="utf-8"))
    about = {"action": wish["action"], "from": wish["version"]}
    if running:
        return {**about, "status": "running", "progress": jobs.last_line(log)}
    if result.is_file():
        return {**about, "status": "done", **json.loads(result.read_text(encoding="utf-8"))}
    return {**about, "status": "failed", "error": jobs.last_line(log) or "calcul interrompu"}


def forget(store: Store, project: str) -> None:
    """Oublie le dernier résultat ; les versions créées restent."""
    lock, log, asked, result = _places(store.settings, store.project(project).id)
    if jobs.is_locked(lock):
        raise BrickFactoryError("un calcul est encore en cours pour ce projet")
    for path in (asked, result, log):
        path.unlink(missing_ok=True)


def run(store: Store, project: str, library: LDrawLibrary | None) -> dict[str, Any]:
    """Fait le calcul demandé (lancé par l'app)."""
    from brick_factory.engine import motion, reuse, variants

    _, _, asked, result = _places(store.settings, project)
    wish = Wish.model_validate_json(asked.read_text(encoding="utf-8"))

    def tell(done: int, total: int, text: str) -> None:
        print(f"{text} ({done + 1} sur {total})" if total > 1 else text, flush=True)

    found: dict[str, Any]
    if wish.action == "variants":
        made = variants.propose(store, project, wish.version, library=library, progress=tell)
        found = {"version": made[-1].number, "notes": []}
    elif wish.action == "stock":
        tell(0, 1, "Essais avec les pièces du stock")
        version, reused = reuse.rebuild(
            store, project, wish.version, size=wish.size, take_apart=wish.take_apart,
            library=library, progress=tell,
        )  # fmt: skip
        found = {"version": version.number, "notes": reused.generated.warnings}
    else:
        assert wish.motion is not None
        tell(0, 1, "Pose du mécanisme, puis des briques autour")
        version, generated, moving = motion.animate_version(
            store, project, wish.motion, wish.version, size=wish.size, library=library
        )
        found = {"version": version.number, "notes": [*moving.notes, *generated.warnings]}
    result.write_text(json.dumps(found, ensure_ascii=False), encoding="utf-8")
    return found
