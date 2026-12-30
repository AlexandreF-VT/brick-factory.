"""Notice d'une version enregistrée : calcul, fichiers, et suivi du travail en cours.

Les fichiers vont dans ``projects/<projet>/notices/vNNN/``, à côté des versions et non
dedans : une version ne change jamais, alors qu'une notice peut être refaite.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from bisect import bisect_right
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from brick_factory.config import REPO_ROOT
from brick_factory.engine.mosaic import is_mosaic
from brick_factory.errors import BrickFactoryError, NoModelError, NotFoundError
from brick_factory.instructions.plan import (
    Adjustment,
    Plan,
    Replay,
    Scene,
    adjust,
    frame_of,
    make_plan,
    offset,
    replay,
)
from brick_factory.instructions.structure import Node, read_structure
from brick_factory.jobs import gently, is_alive, places
from brick_factory.project.store import Store, Version
from brick_factory.sources.ldraw_geometry import LDrawLibrary

PLAN_FILE = "plan.json"
RESULT_FILE = "notice.json"
PROGRESS_FILE = "progress.json"
LOG_FILE = "notice.log"
_VERSION = 1
"""À augmenter quand un plan enregistré n'est plus lisible par le code."""


class Notice(BaseModel):
    """Notice terminée."""

    project: str
    version: int
    digest: str
    """Empreinte de la version au moment du calcul."""
    page_format: str
    pdf: str
    ldraw: str
    pages: int
    steps: int
    lots: int
    bags: list[int] = Field(default_factory=list)
    """Première étape de chaque sachet ; vide dans une notice d'avant la version 1.15."""
    subassemblies: int
    step_pages: dict[str, int]
    replay: Replay
    changes: list[str] = Field(default_factory=list)
    app: str = ""

    def summary(self) -> dict[str, Any]:
        """Version courte pour Claude."""
        result: dict[str, Any] = {
            "status": "ready",
            "project": self.project,
            "version": self.version,
            "file": self.pdf,
            "ldraw_file": self.ldraw,
            "format": self.page_format,
            "pages": self.pages,
            "steps": self.steps,
            "subassemblies": self.subassemblies,
            "replay": "ok" if self.replay.ok else "problems",
        }
        if self.lots > 1:
            result["bags"] = self.lots
        if self.changes:
            result["changes"] = self.changes
        if not self.replay.ok or self.replay.unsure:
            result["to_check"] = {
                name: labels[:20]
                for name, labels in self.replay.model_dump(
                    include={"missing", "repeated", "floating", "blocked", "unsure", "hidden"}
                ).items()
                if labels
            }
        return result


class _Saved(BaseModel):
    format: int = _VERSION
    digest: str
    plan: Plan


def folder(store: Store, version: Version) -> Path:
    root = store.settings.projects_dir / version.project_id / "notices"
    return root / f"v{version.number:03d}"


def load(store: Store, version: Version) -> Notice | None:
    """Notice de cette version, si elle existe et décrit toujours ses fichiers."""
    try:
        text = (folder(store, version) / RESULT_FILE).read_text(encoding="utf-8")
        found = Notice.model_validate_json(text)
    except (OSError, ValueError):
        return None
    current = found.digest == version.digest and Path(found.pdf).is_file()
    return found if current else None


def previous_format(store: Store, version: Version) -> str:
    notice = load(store, version)
    return notice.page_format if notice else "A4"


#: Pièces par étape d'une mosaïque : une couleur d'une section se pose d'un coup, à plat.
MOSAIC_PIECES = 64


def load_plan(store: Store, version: Version) -> Plan | None:
    try:
        text = (folder(store, version) / PLAN_FILE).read_text(encoding="utf-8")
        saved = _Saved.model_validate_json(text)
    except (OSError, ValueError):
        return None
    return saved.plan if (saved.digest, saved.format) == (version.digest, _VERSION) else None


def build(
    store: Store,
    version: Version,
    library: LDrawLibrary | None,
    *,
    page_format: str | None = None,
    max_pieces: int | None = None,
    adjustments: Sequence[Adjustment] = (),
    restart: bool = False,
    progress: Callable[[int, int], None] | None = None,
) -> Notice:
    """Calcule la notice et l'écrit. Une notice déjà retouchée garde ses retouches.

    ``page_format`` : A4 par défaut, ou celui de la notice déjà faite.
    ``max_pieces`` : pièces par étape, 6 par défaut ; un autre nombre redécoupe tout, comme
    ``restart``.
    """
    from brick_factory import __version__
    from brick_factory.instructions.export import to_mpd
    from brick_factory.instructions.layout import FORMATS, write_pdf

    check_ready(store, version, library)
    assert library is not None
    if page_format is None:
        page_format = previous_format(store, version)
    if page_format not in FORMATS:
        raise BrickFactoryError(f"format inconnu : {page_format} ({', '.join(FORMATS)})")
    model = store.load_model(version)
    scene = Scene(model, library)
    saved = None if restart else load_plan(store, version)
    if saved is not None and max_pieces not in (None, saved.max_pieces):
        saved = None
    if saved is None and adjustments:
        raise BrickFactoryError(
            "retoucher demande une notice déjà faite pour cette version, avec le même "
            "nombre de pièces par étape"
        )
    usual = MOSAIC_PIECES if is_mosaic(store, version) else 6
    plan = saved or make_plan(
        scene, _structure(store, version, scene, library), max_pieces or usual
    )
    changes = adjust(plan, adjustments)
    played = replay(scene, plan)

    target = folder(store, version)
    target.mkdir(parents=True, exist_ok=True)
    stem = f"{version.project_id}-v{version.number:03d}-notice"
    booklet = write_pdf(scene, plan, target / f"{stem}.pdf", page_format, progress)
    width, height = (side / 72 for side in FORMATS[page_format])
    ldraw = target / f"{stem}.mpd"
    _write(ldraw, to_mpd(scene, plan, (width, height)))
    _write(target / PLAN_FILE, _Saved(digest=version.digest, plan=plan).model_dump_json(indent=1))
    notice = Notice(
        project=version.project_id,
        version=version.number,
        digest=version.digest,
        page_format=page_format,
        pdf=str(booklet.path),
        ldraw=str(ldraw),
        pages=booklet.pages,
        steps=booklet.steps,
        lots=booklet.lots,
        bags=booklet.bags,
        subassemblies=sum(bool(s.letter) for s in plan.sections),
        step_pages=booklet.step_pages,
        replay=played,
        changes=changes,
        app=__version__,
    )
    _write(target / RESULT_FILE, notice.model_dump_json(indent=1))
    return notice


def find_version(
    store: Store, query: str, number: int | None, library: LDrawLibrary | None
) -> Version:
    """Version d'un projet ; un numéro de set (« 889 ») est importé au besoin."""
    from brick_factory.sources.set_import import set_version

    try:
        return store.version(query, number)
    except NotFoundError:
        if number is not None or not re.fullmatch(r"\d{3,7}(-\d+)?", query.strip()):
            raise
    if library is None:
        raise BrickFactoryError("bibliothèque LDraw absente : lancer uv run bf setup ldraw")
    return set_version(query, store, library)


def check_ready(store: Store, version: Version, library: LDrawLibrary | None) -> None:
    """Refuse tout de suite ce qui ne peut pas donner de notice."""
    from brick_factory import shapes
    from brick_factory.sources.set_import import instructions_url, load_check

    shapes.require_bricks(store, version)
    if any(importlib.util.find_spec(name) is None for name in ("scipy", "reportlab", "PIL")):
        raise BrickFactoryError(
            "notice impossible : bibliothèques manquantes (uv sync --all-extras)"
        )
    if library is None:
        raise BrickFactoryError("bibliothèque LDraw absente : lancer uv run bf setup ldraw")
    inventory = load_check(store, version)
    if inventory is not None and inventory.layout == "parts":
        raise NoModelError(
            "ce projet est une planche de pièces non assemblée : pas de notice à calculer. "
            f"Notice officielle : {instructions_url(inventory.set_number)}",
            inventory.set_number,
        )


def _structure(store: Store, version: Version, scene: Scene, library: LDrawLibrary) -> Node | None:
    """Sous-ensembles du fichier d'origine, dans cette version ou la dernière qui l'avait."""
    from brick_factory.sources.set_import import SOURCE_FILE

    earlier = [v for v in store.versions(version.project_id) if v.number <= version.number]
    for candidate in reversed(earlier):
        source = store.load_files(candidate, [SOURCE_FILE]).get(SOURCE_FILE)
        if source is not None:
            return read_structure(source, scene.model, scene.matrices, library)
    return None


def _write(path: Path, text: str) -> None:
    """Écriture d'un bloc : un lecteur ne voit jamais un fichier à moitié écrit."""
    draft = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    draft.write_text(text, encoding="utf-8")
    draft.replace(path)


# --- Travail en arrière-plan ---------------------------------------------------------


def start(
    store: Store,
    version: Version,
    library: LDrawLibrary | None,
    *,
    page_format: str | None = None,
    max_pieces: int | None = None,
    adjustments: Sequence[Adjustment] = (),
    restart: bool = False,
) -> None:
    """Lance le calcul dans un autre programme : une grande notice prend des minutes."""
    check_ready(store, version, library)
    if adjustments:
        plan = load_plan(store, version)
        if plan is None:
            raise BrickFactoryError("retoucher demande une notice déjà faite pour cette version")
        adjust(plan.model_copy(deep=True), adjustments)  # une étape inconnue est dite ici
    if (state := _state(store, version)) and state["status"] == "running":
        raise BrickFactoryError("la notice de cette version est déjà en cours de calcul")
    target = folder(store, version)
    target.mkdir(parents=True, exist_ok=True)
    command = [
        *gently(), sys.executable, "-m", "brick_factory", "notice", version.project_id,
        "--version", str(version.number), "--track",
    ]  # fmt: skip
    if page_format is not None:
        command += ["--format", page_format]
    if max_pieces is not None:
        command += ["--max-pieces", str(max_pieces)]
    if restart:
        command.append("--restart")
    if adjustments:
        command += ["--adjust", json.dumps([a.model_dump() for a in adjustments])]
    with (target / LOG_FILE).open("wb") as log:
        process = subprocess.Popen(
            command,
            cwd=REPO_ROOT,
            env={**os.environ, **places(store.settings)},
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            start_new_session=True,
        )
    track(store, version, pid=process.pid)


def track(store: Store, version: Version, **state: Any) -> None:
    """Note l'avancement : ``pid``, puis ``done`` et ``total`` pages, ou ``error``."""
    _write(folder(store, version) / PROGRESS_FILE, json.dumps(state, ensure_ascii=False))


def _state(store: Store, version: Version) -> dict[str, Any] | None:
    try:
        text = (folder(store, version) / PROGRESS_FILE).read_text(encoding="utf-8")
        state: dict[str, Any] = json.loads(text)
    except (OSError, ValueError):
        return None
    if "error" in state:
        return {"status": "failed", "error": state["error"]}
    if state.get("finished"):
        return {"status": "ready"}
    if not is_alive(int(state["pid"])):
        log = folder(store, version) / LOG_FILE
        return {"status": "failed", "error": f"calcul interrompu (détails : {log})"}
    result: dict[str, Any] = {"status": "running"}
    if state.get("total"):
        result["pages_done"], result["pages_total"] = state["done"], state["total"]
    return result


def status(store: Store, version: Version, wait_s: float = 0.0) -> dict[str, Any]:
    """État de la notice ; attend la fin du calcul au plus ``wait_s`` secondes."""
    deadline = time.monotonic() + wait_s
    while True:
        state = _state(store, version)
        if state is None or state["status"] != "running" or time.monotonic() >= deadline:
            break
        time.sleep(0.3)
    if state is not None and state["status"] != "ready":
        return {"project": version.project_id, "version": version.number, **state}
    notice = load(store, version)
    if notice is None:
        return {"project": version.project_id, "version": version.number, "status": "none"}
    return notice.summary()


# --- Pour la visionneuse ---------------------------------------------------------------


def describe(store: Store, version: Version) -> dict[str, Any]:
    """Étapes à monter en 3D et sachets, ou ``{"steps": []}`` s'il n'y a pas de notice."""
    import numpy as np

    notice, plan = load(store, version), load_plan(store, version)
    if notice is None or plan is None:
        return {"steps": []}
    model = store.load_model(version)
    # La visionneuse a l'axe Y vers le haut : ``turn`` redresse le sous-ensemble comme sur
    # le papier, ``look`` est la direction du regard.
    to_viewer = np.array([[1.0, 0, 0], [0, 0, 1], [0, -1, 0]])
    # Repère du fichier LDraw, celui où la visionneuse déplace une pièce (Y vers le bas).
    to_ldraw = np.array([[1.0, 0, 0], [0, 0, -1], [0, 1, 0]])

    def rows(pieces: Iterable[int], times: int = 1) -> list[dict[str, Any]]:
        """Pièces à prendre ; ``piece`` en est un exemple, pour en dessiner la vignette."""
        counts: dict[tuple[str, int], dict[str, Any]] = {}
        for p in pieces:
            brick = model.bricks[p]
            row = counts.setdefault(
                (brick.ldraw_id, brick.color_code),
                {"name": brick.name, "color": brick.color_name,
                 "color_value": brick.color_value, "count": 0, "piece": p},
            )  # fmt: skip
            row["count"] += times
        return list(counts.values())

    starts = notice.bags or [0]
    bags: list[list[int]] = [[] for _ in starts]
    built: dict[int, list[int]] = {}
    steps = []
    for n, (s, k) in enumerate(plan.flow):
        section, step = plan.sections[s], plan.sections[s].steps[k]
        bag = bisect_right(starts, n)
        if not section.letter:  # un sous-ensemble est compté à l'étape qui le pose
            bags[bag - 1] += step.added
        # Un chapitre ne montre que ses pièces, comme sur le papier.
        done = built.setdefault(s, [])
        done += step.added
        upright = frame_of(section)[:3, :3]
        turn = to_viewer @ np.linalg.inv(upright) @ to_viewer.T
        label = plan.label(s, k)
        steps.append(
            {
                "label": label,
                "letter": section.letter,
                "count": section.count,
                "page": notice.step_pages.get(label),
                "shown": list(done),
                "added": step.added,
                # Gestes, dans l'ordre : pièces posées ensemble, et côté d'où elles arrivent.
                "moves": [
                    {"pieces": group, "from": (to_ldraw @ upright @ offset(way, 1.0)).tolist()}
                    for group, way in step.moves()
                ],
                "lift": step.lift,
                "bag": bag,
                "turn": turn.ravel().tolist(),
                "look": (to_viewer @ step.view.axes()[2]).tolist(),
                "parts": rows(step.pieces, section.count),
                "subassembly": None
                if step.section is None
                else {"letter": plan.sections[step.section].letter, "count": len(step.subs)},
                "doubt": step.doubt == "hidden",
            }
        )
    return {
        "steps": steps,
        "bags": [
            {"number": n, "first": first, "pieces": len(pieces), "parts": rows(pieces)}
            for n, (first, pieces) in enumerate(zip(starts, bags, strict=True), start=1)
        ],
        "pages": notice.pages,
        "pdf": f"/api/projects/{version.project_id}/versions/{version.number}/instructions.pdf",
    }
