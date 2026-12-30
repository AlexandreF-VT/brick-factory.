"""Plan de fabrication d'une version : calcul, fichiers, découpe, et suivi du travail.

Les fichiers vont dans ``projects/<projet>/fabrication/vNNN/`` : ``plan.json``, un 3MF par
plateau (à ouvrir dans Bambu Studio), le même découpé (``.gcode.3mf``), et la liste des
pièces. Refaire un plan ne touche pas à la version.
"""

from __future__ import annotations

import csv
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from brick_factory import __version__
from brick_factory.config import REPO_ROOT
from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.fabrication import shopping
from brick_factory.fabrication.planning import (
    FabricationPlan,
    Options,
    Plate,
    bill,
    make_plates,
)
from brick_factory.fabrication.profiles import FINE_NOZZLE, NOZZLE, load_filament, load_printer
from brick_factory.jobs import gently, is_alive, places
from brick_factory.project.hashing import file_sha256
from brick_factory.project.store import Store, Version, slugify
from brick_factory.sources.ldraw_geometry import LDrawLibrary

if TYPE_CHECKING:
    from brick_factory.geometry.fabrication import CalibrationProfile

PLAN_FILE = "plan.json"
COUPONS_FILE = "calibration.json"
"""Présent dans la version d'une plaque de calibration."""
NO_CALIBRATION = "aucun"
FINE_LAYER_MM = 0.08
"""Couche des minifigs, avec la buse fine."""
PARTS_FILE = "liste-pieces.csv"
PROGRESS_FILE = "progress.json"
LOG_FILE = "fabrication.log"

Progress = Callable[[str, int, int], None]

#: Ce qu'une impression en ABS d'une seule couleur ne rend pas, d'après le nom LDraw.
_LIMITS = (
    (r"\b(tyre|tire|rubber)\b", "caoutchouc remplacé par de l'ABS rigide"),
    (r"\(complete\)", "assemblages imprimés d'un seul bloc, sans pièce mobile"),
    (r"\bpattern\b", "décors non imprimés, à refaire à la main ou en autocollant"),
)


def folder(store: Store, version: Version) -> Path:
    root = store.settings.projects_dir / version.project_id / "fabrication"
    return root / f"v{version.number:03d}"


def clean_folder(store: Store, version: Version) -> Path:
    """Dossier des plateaux, vidé du plan précédent."""
    target = folder(store, version)
    if target.exists():
        for old in (*target.glob("*.3mf"), target / PLAN_FILE):
            old.unlink(missing_ok=True)
    target.mkdir(parents=True, exist_ok=True)
    return target


def load(store: Store, version: Version) -> FabricationPlan | None:
    """Plan de cette version, s'il existe et décrit toujours ses fichiers."""
    try:
        text = (folder(store, version) / PLAN_FILE).read_text(encoding="utf-8")
        plan = FabricationPlan.model_validate_json(text)
    except (OSError, ValueError):
        return None
    return plan if plan.digest == version.digest else None


def require(store: Store, version: Version) -> FabricationPlan:
    plan = load(store, version)
    if plan is None:
        raise NotFoundError(
            f"pas encore de plateaux pour {version.project_id}, version {version.number} : "
            "appeler fabrication_plan"
        )
    return plan


def make(
    store: Store,
    version: Version,
    library: LDrawLibrary | None,
    options: Options | None = None,
    progress: Progress | None = None,
) -> FabricationPlan:
    """Répartit les pièces sur les plateaux et écrit les 3MF. Rien n'est découpé."""
    from brick_factory import shapes
    from brick_factory.engine.reuse import available
    from brick_factory.fabrication.meshes import PartMeshes
    from brick_factory.fabrication.plate_file import write_plate
    from brick_factory.geometry.fabrication import resolve
    from brick_factory.project import quality
    from brick_factory.sources.ldraw_geometry import OverlayLibrary

    check_ready(store, version)
    if shapes.is_shape(store, version):
        return shapes.make_plan(store, version, options, progress)
    options = options or default_options(store, version)
    model = store.load_model(version)
    printer = load_printer(options.printer)
    if library is not None and model.embedded:
        library = OverlayLibrary(library, model.embedded)
    if is_coupons(store, version):
        raise BrickFactoryError(
            "plaque de calibration : ses plateaux se préparent avec calibration_start"
        )
    profile = calibration_for(store, options)
    options = options.model_copy(update={"calibration": profile.id if profile else NO_CALIBRATION})
    base = profile.fabrication if profile else resolve(filament=options.filament)
    fab, fit_level = quality.tuned_fit(store, base)
    meshes = PartMeshes(store.settings, fab, library, model.embedded)
    bed = printer.build_volume_mm
    plates, skipped, taken = make_plates(
        model,
        meshes,
        options,
        (bed.x, bed.y, bed.z),
        steps=_notice_order(store, version, len(model.bricks)),
        stock=available(store, version) if options.use_stock else None,
        progress=(lambda done, total: progress("pièces", done, total)) if progress else None,
    )
    target = clean_folder(store, version)
    for plate in plates:
        stem = f"{version.project_id}-v{version.number:03d}-p{plate.number:02d}"
        path = target / f"{stem}-{slugify(plate.color_name)}.3mf"
        placed = [(meshes.get(i.part), i.name, i.x, i.y) for i in plate.items]
        write_plate(placed, path)
        plate.file, plate.sha256 = str(path), file_sha256(path)
    plan = FabricationPlan(
        project=version.project_id,
        version=version.number,
        digest=version.digest,
        options=options,
        plates=plates,
        skipped=skipped,
        warnings=_advice(plates, profile, options.nozzle),
        from_stock=taken,
        fabrication=fab,
        fit_base=quality.fit_base(base),
        fit_level=fit_level,
        app=__version__,
    )
    _write_parts(plan, target / PARTS_FILE)
    save(store, version, plan)
    return plan


def default_options(store: Store, version: Version) -> Options:
    """Réglages habituels de cette version : le stock s'il a servi, la buse fine d'une minifig."""
    from brick_factory.engine import minifig
    from brick_factory.engine.reuse import from_stock

    options = Options(use_stock=from_stock(store, version) is not None)
    if minifig.load(store, version) is not None:
        options.nozzle, options.layer_height = FINE_NOZZLE, FINE_LAYER_MM
    return options


def slice_all(
    store: Store,
    version: Version,
    numbers: Sequence[int] | None = None,
    progress: Progress | None = None,
) -> FabricationPlan:
    """Découpe les plateaux demandés, ou tous ceux qui ne le sont pas encore."""
    from brick_factory.fabrication.slicing import find_slicer, slice_plate
    from brick_factory.project import quality

    plan = require(store, version)
    printer = load_printer(plan.options.printer)
    filament = load_filament(plan.options.filament)
    chosen = [plan.plate(n) for n in numbers] if numbers else plan.plates
    todo = [p for p in chosen if p.sliced is None or not Path(p.sliced.file).is_file()]
    if not todo:
        return plan
    tuning = quality.tuning(store)
    slicer = find_slicer(store.settings, printer.slicing(plan.options.nozzle).machine)
    for done, plate in enumerate(todo):
        if progress:
            progress("découpe", done, len(todo))
        source = Path(plate.file)
        plate.sliced, plate.error = None, ""
        try:
            if not source.is_file() or file_sha256(source) != plate.sha256:
                raise BrickFactoryError("le plateau a changé : refaire fabrication_plan")
            plate.sliced = slice_plate(
                slicer, printer, filament, plate, plan.options.layer_height, source,
                source.with_name(source.name.removesuffix(".3mf") + ".gcode.3mf"),
                plan.options.infill, tuning, plan.options.nozzle,
                store.settings.cache_dir / "decoupes",
            )  # fmt: skip
        except BrickFactoryError as error:
            plate.error = str(error)  # les autres plateaux continuent
        save(store, version, plan)
    if progress:
        progress("découpe", len(todo), len(todo))
    return plan


def check_ready(store: Store, version: Version) -> None:
    if any(importlib.util.find_spec(name) is None for name in ("cadquery", "trimesh")):
        raise BrickFactoryError("bibliothèques manquantes : uv sync --all-extras")
    if store.current_digest(version) != version.digest:
        raise BrickFactoryError("les fichiers de cette version ont changé : en créer une autre")


def _notice_order(store: Store, version: Version, count: int) -> list[int] | None:
    """Rang de l'étape de la notice où chaque brique est posée."""
    from brick_factory.instructions.build import load_plan

    booklet = load_plan(store, version)
    if booklet is None:
        return None
    ranks = [len(booklet.flow)] * count
    for rank, (section, step) in enumerate(booklet.flow, start=1):
        for piece in booklet.sections[section].steps[step].added:
            ranks[piece] = min(ranks[piece], rank)
    return ranks


def is_coupons(store: Store, version: Version) -> bool:
    """Cette version est une plaque d'éprouvettes (voir ``calibration/assist.py``)."""
    return bool(store.load_files(version, [COUPONS_FILE]))


def calibration_for(store: Store, options: Options) -> CalibrationProfile | None:
    """Profil calibré demandé, sinon celui en service. ``None`` : réglages de départ."""
    from brick_factory.geometry.fabrication import load_calibration

    if options.calibration == NO_CALIBRATION:
        return None
    asked = options.calibration or store.active_calibration()
    if asked is None:
        return None
    name = Path(asked).name.removesuffix(".toml")
    path = store.settings.profiles_dir / "calibrations" / f"{name}.toml"
    if not path.is_file():
        raise BrickFactoryError(f"profil calibré inconnu : {name}")
    return load_calibration(path)


def _advice(plates: list[Plate], profile: CalibrationProfile | None, nozzle: float) -> list[str]:
    found = []
    if nozzle != NOZZLE:
        found.append(
            f"buse de {nozzle:g} mm à monter avant d'imprimer".replace(".", ",")
            + " : ces plateaux sont découpés pour elle, pas pour la buse de 0,4 mm"
        )
        if profile is not None:
            found.append(
                "emboîtement calibré avec la buse de 0,4 mm : essayer une main et un bras d'abord"
            )
    if profile is None:
        found.append("réglages d'emboîtement de départ, pas encore calibrés : imprimer d'abord M1")
    elif others := sorted({p.color_name for p in plates} - {profile.color}):
        found.append(
            f"emboîtement calibré avec l'ABS {profile.color} : essayer une pièce avant de "
            f"tout imprimer en {', '.join(others)}"
        )
    clear = sorted({p.color_name for p in plates if "transparent" in p.color_name.lower()})
    if clear:
        found.append(f"couleurs transparentes ({', '.join(clear)}) : prévoir un ABS translucide")
    names = sorted({item.name for p in plates for item in p.items})
    for pattern, told in _LIMITS:
        if some := [n for n in names if re.search(pattern, n, re.IGNORECASE)]:
            more = f" et {len(some) - 3} autres" if len(some) > 3 else ""
            found.append(f"{told} : {', '.join(some[:3])}{more}")
    return found


def _write_parts(plan: FabricationPlan, path: Path) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter=";")
        writer.writerow(["pièce", "nom", "couleur", "à imprimer", "dont rechange", "plateaux"])
        for row in bill(plan):
            on = [
                str(p.number)
                for p in plan.plates
                if p.color_name == row["color"] and any(i.part == row["part"] for i in p.items)
            ]
            writer.writerow(
                [row["part"], row["name"], row["color"], row["count"], row["spares"], " ".join(on)]
            )
        for lost in plan.skipped:
            writer.writerow([lost.part, lost.name, lost.color, 0, 0, f"écartée : {lost.reason}"])


def write_text(path: Path, text: str) -> None:
    draft = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    draft.write_text(text, encoding="utf-8")
    draft.replace(path)


def save(store: Store, version: Version, plan: FabricationPlan) -> None:
    write_text(folder(store, version) / PLAN_FILE, plan.model_dump_json(indent=1))


# --- Résumés -------------------------------------------------------------------------


def duration(seconds: int) -> str:
    minutes = max(1, round(seconds / 60))
    days, rest = divmod(minutes, 24 * 60)
    hours, minutes = divmod(rest, 60)
    if days:
        return f"{days} j {hours} h"
    return f"{hours} h {minutes:02d}" if hours else f"{minutes} min"


def grams(plate: Plate, density: float) -> float:
    """Poids lu dans la découpe, ou estimé depuis le volume plein."""
    return plate.sliced.grams if plate.sliced else round(plate.volume_cm3 * density, 1)


def summary(store: Store, version: Version, plan: FabricationPlan) -> dict[str, Any]:
    """Version courte pour Claude."""
    from brick_factory.project import costs
    from brick_factory.project.prints import PrintDesk

    desk = PrintDesk(store)
    density = load_filament(plan.options.filament).density_g_cm3
    sliced = [p for p in plan.plates if p.sliced]
    result: dict[str, Any] = {
        "project": plan.project,
        "version": plan.version,
        "folder": str(folder(store, version)),
        "plates_count": len(plan.plates),
        "plates_sliced": len(sliced),
        "pieces": sum(len(p.items) for p in plan.plates),
        "spares": sum(i.spare for p in plan.plates for i in p.items),
        "layer_height_mm": plan.options.layer_height,
        "nozzle_mm": plan.options.nozzle,
        "plates": [
            {
                "plate": p.number,
                "color": p.color_name,
                "pieces": len(p.items),
                "supports": p.supports,
                "first_step": p.first_step,
                "grams": grams(p, density),
                **(
                    {"duration": duration(p.sliced.seconds), "warnings": p.sliced.warnings}
                    if p.sliced
                    else {"error": p.error}
                    if p.error
                    else {"duration": "pas encore découpé"}
                ),
                "approval": desk.approval_status(plan, p)["status"],
                "prints_done": desk.done(plan, p.number),
            }
            for p in plan.plates[:40]
        ],
        "cost_eur": costs.for_plan(store, plan),
        "filament": shopping.for_plan(store, plan),
    }
    if len(sliced) == len(plan.plates) and sliced:
        result["total_duration"] = duration(sum(p.sliced.seconds for p in sliced if p.sliced))
    if plan.skipped:
        result["not_printable"] = [
            f"{s.count}× {s.part} {s.name}, {s.color} : {s.reason}" for s in plan.skipped[:12]
        ]
        result["not_printable_count"] = sum(s.count for s in plan.skipped)
    if plan.from_stock:
        result["from_stock"] = plan.from_stock
    if plan.warnings:
        result["warnings"] = plan.warnings
    return result


# --- Travail en arrière-plan ---------------------------------------------------------


def start(
    store: Store,
    version: Version,
    *,
    options: Options | None = None,
    slice_plates: Sequence[int] | None = None,
) -> None:
    """Lance le calcul (``options``) ou la découpe (``slice_plates``, vide = tous)."""
    check_ready(store, version)
    if (state := work_state(store, version)) and state["status"] == "running":
        raise BrickFactoryError("un calcul est déjà en cours pour cette version")
    command = [
        *gently(), sys.executable, "-m", "brick_factory", "plates", version.project_id,
        "--version", str(version.number), "--track",
    ]  # fmt: skip
    if options is not None:
        command += ["--no-slice", "--options", options.model_dump_json()]
    else:
        require(store, version)
        command.append("--keep")
        for number in slice_plates or ():
            command += ["--plate", str(number)]
    target = folder(store, version)
    target.mkdir(parents=True, exist_ok=True)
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
    """Note l'avancement : ``pid``, puis ``stage``, ``done``, ``total``, ou ``error``."""
    path = folder(store, version) / PROGRESS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    write_text(path, json.dumps(state, ensure_ascii=False))


def work_state(store: Store, version: Version) -> dict[str, Any] | None:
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
    return {"status": "running", **{k: state[k] for k in ("stage", "done", "total") if k in state}}


def status(store: Store, version: Version, wait_s: float = 0.0) -> dict[str, Any]:
    """État du plan ; attend la fin du calcul au plus ``wait_s`` secondes."""
    deadline = time.monotonic() + wait_s
    while True:
        state = work_state(store, version)
        if state is None or state["status"] != "running" or time.monotonic() >= deadline:
            break
        time.sleep(0.3)
    if state is not None and state["status"] != "ready":
        return {"project": version.project_id, "version": version.number, **state}
    plan = load(store, version)
    if plan is None:
        return {"project": version.project_id, "version": version.number, "status": "none"}
    return {"status": "ready", **summary(store, version, plan)}
