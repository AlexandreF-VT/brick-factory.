"""Calibration assistée : préparer une plaque, noter chaque éprouvette, corriger le profil.

Une plaque de calibration est une version d'un projet ``calibration-m1`` (à ``m4``). Ses
plateaux suivent donc le chemin de toutes les impressions : découpe, validation avec le code
d'Alexandre, une seule fois. ``calibration.json``, dans la version, dit ce que vaut chaque
éprouvette ; les notes sont dans la base.

Le profil calibré est **recalculé** depuis toutes les notes à chaque changement : corriger une
note corrige le réglage. Il ne sert aux nouvelles pièces qu'une fois mis en service, et
seulement pour des éprouvettes réellement imprimées : avec l'imprimante simulée, on peut
essayer le parcours sans fausser les vrais réglages.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Literal, get_args

from pydantic import BaseModel, Field

from brick_factory.calibration.coupons import (
    MODEL_TITLES,
    Coupon,
    GridSettings,
    LabelFace,
    Orientation,
    coupons_for,
)
from brick_factory.calibration.fit import fit, shrink_percent
from brick_factory.config import REPO_ROOT
from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.fabrication import build as fabrication
from brick_factory.fabrication.planning import (
    COUPON_PREFIX,
    FabricationPlan,
    Item,
    Options,
    Plate,
    Wanted,
    fill,
)
from brick_factory.fabrication.profiles import load_filament, load_printer
from brick_factory.geometry.fabrication import (
    OFFSET_DESCRIPTIONS,
    CalibrationProfile,
    FabricationParams,
    Offsets,
    resolve,
    save_calibration,
)
from brick_factory.jobs import gently, places
from brick_factory.parts.colors import Color, resolve_color
from brick_factory.parts.nominal import NOMINAL
from brick_factory.project.hashing import file_sha256
from brick_factory.project.model import Brick, place
from brick_factory.project.prints import PrintDesk
from brick_factory.project.store import Store, Version, _iso, _now, slugify

NOZZLE_MM = 0.4
FINE_STEP, FINE_COUNT = 0.01, 5
FINE_ENOUGH = 0.015
"""Pas de grille en dessous duquel affiner encore n'a plus de sens."""
MAX_OFFSET = 0.3
"""Au-delà, le défaut vient de l'impression, pas du réglage."""
LONG_MM = 40.0
"""Cote minimale pour mesurer un retrait au pied à coulisse."""
SHRINK_RANGE = (0.0, 2.0)
REPEAT_GOAL = 0.9
"""Part des pièces de M4 qui doivent être au moins « presque » bonnes."""

Feel = Literal["trop_lache", "un_peu_lache", "parfait", "un_peu_serre", "trop_serre"]
FEELS: dict[Feel, int] = {name: level - 2 for level, name in enumerate(get_args(Feel))}
_FEEL_OF = {level: name for name, level in FEELS.items()}

#: Nom court de ce que règle chaque série.
LABELS = {
    "stud": "Tenons",
    "tube": "Tubes sous les briques",
    "pin": "Plots sous les briques étroites",
    "rib": "Nervures intérieures",
    "technic_hole": "Trous Technic",
    "axle": "Axes",
    "axle_hole": "Trous en croix",
    "technic_pin": "Pins Technic",
    "bar": "Barres",
    "clip": "Clips",
    "shrink": "Retrait de l'ABS",
    "shape": "Formes",
    "repeat": "Répétabilité",
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS calibration_ratings (
    project_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    code TEXT NOT NULL,
    feel INTEGER,
    length_mm REAL,
    width_mm REAL,
    note TEXT NOT NULL,
    at TEXT NOT NULL,
    PRIMARY KEY (project_id, version, code)
);
"""


class RunCoupon(BaseModel):
    code: str
    variable: str
    offset: float
    test: str
    name: str
    length_mm: float
    width_mm: float


class Run(BaseModel):
    """Contenu de ``calibration.json`` : une plaque, ses éprouvettes, son point de départ."""

    model: str
    profile: str
    printer: str
    filament: str
    color: str
    color_code: int
    color_value: str
    fine: bool
    step: float | None
    base: FabricationParams
    centers: dict[str, float]
    coupons: list[RunCoupon]


class Rating(BaseModel):
    """Résultat d'une éprouvette. Tout laisser vide efface la note."""

    code: str = Field(description="Code gravé sur la pièce : S3, T7…")
    feel: Feel | None = Field(None, description="Ressenti en l'emboîtant avec une vraie LEGO")
    length_mm: float | None = Field(None, gt=0, lt=300, description="Plaques L : longueur")
    width_mm: float | None = Field(None, gt=0, lt=300, description="Plaques L : largeur")
    note: str = Field("", max_length=300)


# --- Préparer une plaque ----------------------------------------------------------------


def start(
    store: Store,
    model: str,
    color: str | int = "gris clair",
    *,
    fine: bool = False,
    printer: str = "bambu_x2d",
    filament: str = "abs_generic",
) -> Version:
    """Crée la plaque et lance sa préparation (pièces, plateaux, découpe) à part.

    Les séries sont centrées sur les réglages déjà trouvés. ``fine`` : pas de 0,01 mm.
    """
    model = model.upper()
    chosen = resolve_color(color)
    profile_id = _profile_id(printer, filament, chosen)
    base = _compute(store, profile_id, filament).fabrication
    settings = GridSettings(
        step=FINE_STEP if fine else None,
        count=FINE_COUNT if fine else None,
        centers=base.offsets.model_dump(),
    )
    try:
        coupons = _upright(model, settings)
    except ValueError as error:
        raise BrickFactoryError(str(error)) from error
    if fine and model != "M1" and not any(c.variable in OFFSET_DESCRIPTIONS for c in coupons):
        raise BrickFactoryError(f"{model} n'a pas de série à affiner")
    if fine:  # les pièces sans variable sont déjà jugées
        coupons = [c for c in coupons if c.variable in OFFSET_DESCRIPTIONS]
    run = Run(
        model=model,
        profile=profile_id,
        printer=printer,
        filament=filament,
        color=chosen.name,
        color_code=chosen.code,
        color_value=chosen.value,
        fine=fine,
        step=settings.step,
        base=base,
        centers=dict(settings.centers),
        coupons=[_described(c) for c in coupons],
    )
    title = f"Calibration {model}"
    try:
        project = store.project(title)
    except NotFoundError:
        project = store.create_project(title)
    drawing = place(f"{MODEL_TITLES[model]}, {chosen.name}", _laid_out(coupons, chosen))
    version = store.add_version(
        project.id,
        drawing,
        drawing.to_ldraw(),
        note=f"{len(coupons)} éprouvettes" + (", série fine" if fine else ""),
        files={fabrication.COUPONS_FILE: run.model_dump_json(indent=1)},
    )
    _launch(store, version)
    return version


def _upright(model: str, grid: GridSettings) -> list[Coupon]:
    """Éprouvettes tenons en haut : c'est ainsi que toutes les pièces sont imprimées."""
    return [c for c in coupons_for(model, grid) if c.orientation is Orientation.UP]


def _described(coupon: Coupon) -> RunCoupon:
    width, length = NOMINAL.outer_size(coupon.spec.studs_x, coupon.spec.studs_y)
    return RunCoupon(
        code=coupon.code,
        variable=coupon.variable,
        offset=coupon.offset,
        test=coupon.test,
        name=coupon.spec.display_name,
        length_mm=length,
        width_mm=width,
    )


def _laid_out(coupons: Sequence[Coupon], color: Color) -> list[Brick]:
    """Éprouvettes posées à plat, en rangées, pour la visionneuse."""
    bricks = []
    x = y = row = 0
    for coupon in coupons:
        wide, deep = coupon.spec.studs_x, coupon.spec.studs_y
        if x and x + wide > 32:
            x, y, row = 0, y + row + 1, 0
        bricks.append(Brick(part=coupon.spec.part_id, color=color.code, x=x, y=y))
        x, row = x + wide + 1, max(row, deep)
    return bricks


def _launch(store: Store, version: Version) -> None:
    fabrication.check_ready(store, version)
    target = fabrication.folder(store, version)
    target.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, **places(store.settings)}
    env["BRICK_FACTORY_PROFILES_DIR"] = str(store.settings.profiles_dir)
    for name in ("bambu_studio", "orcaslicer"):
        if (tool := getattr(store.settings, name)) is not None:
            env[f"BRICK_FACTORY_{name.upper()}"] = str(tool)
    with (target / fabrication.LOG_FILE).open("wb") as log:
        process = subprocess.Popen(
            [
                *gently(), sys.executable, "-m", "brick_factory", "calibration", "prepare",
                version.project_id, str(version.number),
            ],
            cwd=REPO_ROOT,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            start_new_session=True,
        )  # fmt: skip
    fabrication.track(store, version, pid=process.pid)


def prepare(
    store: Store, version: Version, progress: Callable[[str, int, int], None] | None = None
) -> FabricationPlan:
    """Construit les éprouvettes et leurs plateaux (3MF). Rien n'est découpé."""
    from brick_factory.calibration.plates import oriented_mesh
    from brick_factory.fabrication.meshes import PrintablePart
    from brick_factory.fabrication.plate_file import write_plate

    fabrication.check_ready(store, version)
    run = load_run(store, version)
    grid = GridSettings(step=run.step, count=FINE_COUNT if run.fine else None, centers=run.centers)
    kept = {c.code: c for c in run.coupons}
    coupons = [c for c in _upright(run.model, grid) if c.code in kept]
    if any(c.offset != kept[c.code].offset for c in coupons) or len(coupons) != len(kept):
        raise BrickFactoryError("plaque préparée par une autre version de l'app : en refaire une")
    parts: dict[str, PrintablePart] = {}
    for done, coupon in enumerate(coupons):
        if progress:
            progress("pièces", done, len(coupons))
        parts[coupon.code] = _printable(oriented_mesh(coupon, run.base), coupon)
    printer = load_printer(run.printer)
    bed = printer.build_volume_mm
    wanted = [Wanted(part, f"Éprouvette {code}", 1) for code, part in parts.items()]
    target = fabrication.folder(store, version)
    target.mkdir(parents=True, exist_ok=True)
    plates = []
    for number, placed in enumerate(fill(wanted, (bed.x, bed.y, bed.z), None), start=1):
        path = target / f"{version.project_id}-v{version.number:03d}-p{number:02d}.3mf"
        write_plate([(w.part, w.name, x, y) for w, x, y in placed], path)
        plates.append(
            Plate(
                number=number,
                color_code=run.color_code,
                color_name=run.color,
                color_value=run.color_value,
                supports=False,
                first_step=1,
                items=[
                    Item(part=COUPON_PREFIX + w.part.ldraw_id, name=w.name, x=x, y=y)
                    for w, x, y in placed
                ],
                volume_cm3=sum(w.part.volume_mm3 for w, _, _ in placed) / 1000,
                file=str(path),
                sha256=file_sha256(path),
            )
        )
    plan = FabricationPlan(
        project=version.project_id,
        version=version.number,
        digest=version.digest,
        options=Options(printer=run.printer, filament=run.filament, spares=False),
        plates=plates,
        fabrication=run.base,
    )
    fabrication.save(store, version, plan)
    return plan


def _printable(mesh: Any, coupon: Coupon) -> Any:
    import numpy as np

    from brick_factory.fabrication.meshes import PrintablePart

    vertices = np.asarray(mesh.vertices)
    low, high = vertices.min(axis=0), vertices.max(axis=0)
    vertices = vertices - [(low[0] + high[0]) / 2, (low[1] + high[1]) / 2, low[2]]
    size = high - low
    return PrintablePart(
        ldraw_id=coupon.code,
        vertices=vertices.astype(np.float32),
        faces=np.asarray(mesh.faces, dtype=np.uint32),
        size=(float(size[0]), float(size[1]), float(size[2])),
        volume_mm3=abs(float(mesh.volume)),
        supports=False,
        turned=coupon.label_face is LabelFace.BACK,
    )


# --- Lire et noter ------------------------------------------------------------------------


def load_run(store: Store, version: Version) -> Run:
    text = store.load_files(version, [fabrication.COUPONS_FILE]).get(fabrication.COUPONS_FILE)
    if text is None:
        raise NotFoundError(f"{version.project_id} n'est pas une plaque de calibration")
    try:
        return Run.model_validate_json(text)
    except ValueError as error:
        raise BrickFactoryError("plaque de calibration illisible : en refaire une") from error


def runs(store: Store) -> list[tuple[Version, Run]]:
    """Toutes les plaques, de la plus ancienne à la plus récente."""
    found = []
    for project in store.projects():
        if not project.id.startswith("calibration-"):
            continue
        for version in store.versions(project.id):
            try:
                found.append((version, load_run(store, version)))
            except BrickFactoryError:
                continue  # projet ordinaire qui porte ce nom, ou plaque illisible
    return sorted(found, key=lambda pair: (pair[0].created_at, pair[0].project_id, pair[0].number))


def ratings(store: Store, version: Version) -> dict[str, dict[str, Any]]:
    with store._db() as db:
        db.executescript(_SCHEMA)
        rows = db.execute(
            "SELECT * FROM calibration_ratings WHERE project_id = ? AND version = ?",
            (version.project_id, version.number),
        ).fetchall()
    return {row["code"]: dict(row) for row in rows}


def rate(store: Store, version: Version, given: Sequence[Rating]) -> dict[str, Any]:
    """Note des éprouvettes, recalcule le profil, et le remplace s'il est en service."""
    run = load_run(store, version)
    known = {c.code: c for c in run.coupons}
    lines = []
    for rating in given:
        coupon = known.get(rating.code.strip().upper())
        if coupon is None:
            raise BrickFactoryError(f"éprouvette inconnue sur cette plaque : {rating.code}")
        for wanted, measured in (
            (coupon.length_mm, rating.length_mm),
            (coupon.width_mm, rating.width_mm),
        ):
            if measured is None:
                continue
            if coupon.variable != "shrink":
                raise BrickFactoryError(f"{coupon.code} se note au ressenti, sans mesure")
            if abs(measured / wanted - 1) > 0.05:
                raise BrickFactoryError(
                    f"{coupon.code} : {measured:g} mm mesurés pour {wanted:g} mm attendus, "
                    "à vérifier"
                )
        lines.append((coupon.code, rating))
    with store._db() as db:
        db.executescript(_SCHEMA)
        for code, rating in lines:
            key = (version.project_id, version.number, code)
            db.execute(
                "DELETE FROM calibration_ratings WHERE project_id = ? AND version = ? AND code = ?",
                key,
            )
            if (rating.feel, rating.length_mm, rating.width_mm) == (None, None, None):
                continue
            db.execute(
                "INSERT INTO calibration_ratings VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    *key, None if rating.feel is None else FEELS[rating.feel],
                    rating.length_mm, rating.width_mm, rating.note, _iso(_now()),
                ),
            )  # fmt: skip
        store._log(db, "coupons_rated", project=version.project_id, version=version.number)
    if store.active_calibration() == run.profile:
        _save(store, _compute(store, run.profile, run.filament))
    return describe(store, version)


def printed(store: Store, version: Version) -> str:
    """``real``, ``simulated`` ou ``no``, d'après le journal des impressions."""
    PrintDesk(store).sync()
    with store._db() as db:
        rows = db.execute(
            "SELECT DISTINCT printer FROM prints WHERE project_id = ? AND version = ? "
            "AND result = 'done'",
            (version.project_id, version.number),
        ).fetchall()
    names = {row["printer"] for row in rows}
    return "real" if names - {"simulated"} else "simulated" if names else "no"


# --- Du ressenti au profil ----------------------------------------------------------------


def _profile_id(printer: str, filament: str, color: Color) -> str:
    return f"{printer}__{NOZZLE_MM}__{filament}__{slugify(color.name)}"


def _series(run: Run, notes: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Bilan de chaque série d'une plaque : réglage trouvé, éprouvettes douteuses."""
    result: dict[str, dict[str, Any]] = {}
    for variable in dict.fromkeys(c.variable for c in run.coupons):
        coupons = [c for c in run.coupons if c.variable == variable]
        felt = [
            (c, notes[c.code]["feel"])
            for c in coupons
            if c.code in notes and notes[c.code]["feel"] is not None
        ]
        line: dict[str, Any] = {"rated": len(felt), "total": len(coupons)}
        if variable in OFFSET_DESCRIPTIONS:
            found = fit([(c.offset, feel) for c, feel in felt])
            line |= {
                "verdict": found.verdict.value,
                "offset": found.offset,
                "recheck": [felt[i][0].code for i in found.doubtful],
                "step": round(coupons[1].offset - coupons[0].offset, 4) if coupons[1:] else 0.0,
            }
        elif variable == "shrink":
            sizes = [
                (wanted, notes[c.code][key])
                for c in coupons
                if c.code in notes
                for wanted, key in ((c.length_mm, "length_mm"), (c.width_mm, "width_mm"))
                if wanted >= LONG_MM and notes[c.code][key] is not None
            ]
            value = shrink_percent(sizes, run.base.xy_shrink_percent)
            inside = value is not None and SHRINK_RANGE[0] <= value <= SHRINK_RANGE[1]
            line |= {
                "rated": sum(c.code in notes for c in coupons),
                "verdict": "missing" if value is None else "found" if inside else "implausible",
                "percent": value,
            }
        elif variable == "repeat":
            near = sum(abs(feel) <= 1 for _, feel in felt)
            mean = sum(feel for _, feel in felt) / len(felt) if felt else 0.0
            good = bool(felt) and near / len(felt) >= REPEAT_GOAL and abs(mean) <= 0.5
            done = len(felt) >= len(coupons) / 2
            line |= {
                "verdict": "missing" if not done else "found" if good else "uneven",
                "near": near,
                "mean": round(mean, 2),
            }
        else:
            line["verdict"] = "found" if felt else "missing"
        result[variable] = line
    return result


def _compute(store: Store, profile_id: str, filament: str) -> CalibrationProfile:
    """Profil déduit de toutes les notes : pour chaque réglage, la dernière plaque décide."""
    start_from = resolve(filament=filament)
    offsets: dict[str, float] = {}
    shrink = start_from.xy_shrink_percent
    used: list[str] = []
    printer, color = "bambu_x2d", ""
    for version, run in runs(store):
        if run.profile != profile_id:
            continue
        printer, color = run.printer, run.color
        for variable, line in _series(run, ratings(store, version)).items():
            if variable in OFFSET_DESCRIPTIONS and line["offset"] is not None:
                offsets[variable] = max(-MAX_OFFSET, min(MAX_OFFSET, line["offset"]))
            elif variable == "shrink" and line["verdict"] == "found":
                shrink = line["percent"]
            else:
                continue
            if (label := f"{run.model} v{version.number}") not in used:
                used.append(label)
    return CalibrationProfile(
        id=profile_id,
        printer=printer,
        nozzle_mm=NOZZLE_MM,
        filament=filament,
        color=color,
        status="calibré" if used else "départ",
        notes=f"Calculé depuis les notes de {', '.join(used)}. Ne pas modifier à la main."
        if used
        else "",
        fabrication=start_from.model_copy(
            update={
                "offsets": Offsets(**offsets),
                "xy_shrink_percent": shrink,
                "source": f"calibration:{profile_id}" if used else start_from.source,
            }
        ),
    )


def _save(store: Store, profile: CalibrationProfile) -> Path:
    path = store.settings.profiles_dir / "calibrations" / f"{profile.id}.toml"
    return save_calibration(profile, path)


def apply(store: Store, version: Version, *, really_printed: bool) -> dict[str, Any]:
    """Met en service le profil de cette plaque : les prochains plateaux l'emploieront.

    Refusé pour des éprouvettes qui n'ont existé qu'en simulation.
    """
    run = load_run(store, version)
    if not really_printed and printed(store, version) != "real":
        raise BrickFactoryError(
            "rien n'a été réellement imprimé d'après le journal : confirmer que ces éprouvettes "
            "ont été imprimées et essayées avec de vraies LEGO"
        )
    profile = _compute(store, run.profile, run.filament)
    if profile.status != "calibré":
        raise BrickFactoryError("pas encore assez de notes : au moins 3 dans une série")
    _save(store, profile)
    store.use_calibration(profile.id)
    return describe(store, version)


def unapply(store: Store) -> None:
    """Revient aux réglages de départ. Les notes et le fichier du profil restent."""
    store.use_calibration(None)


# --- Bilan ----------------------------------------------------------------------------------


def _told(variable: str, line: dict[str, Any]) -> str:
    """Le bilan d'une série, en une phrase."""
    verdict = line["verdict"]
    if variable == "shrink":
        return {
            "missing": "Mesure la longueur et la largeur des plaques au pied à coulisse.",
            "found": f"Retrait mesuré : {line['percent']} %.".replace(".", ",", 1)
            if line["percent"] is not None
            else "",
            "implausible": "Ces mesures donnent un retrait impossible. Reprends-les.",
        }[verdict]
    if variable == "repeat":
        return {
            "missing": "Note au moins la moitié des pièces.",
            "found": f"{line['near']} pièces sur {line['rated']} sont bonnes : le réglage est "
            "fiable.",
            "uneven": "Résultat trop irrégulier, ou décalé. Refais une série M1 fine.",
        }[verdict]
    if variable == "shape":
        return "Contrôle seulement : ces notes ne changent aucun réglage."
    if verdict == "missing":
        left = max(1, 3 - line["rated"])
        return f"Encore {left} note{'s' if left > 1 else ''} au moins pour calculer le réglage."
    amount = f"{line['offset']:+.3f} mm".replace(".", ",").replace("-", "−")
    if verdict == "too_loose":
        return f"Tout est trop lâche, même à {amount}. Il faut une plaque plus serrée."
    if verdict == "too_tight":
        return f"Tout est trop serré, même à {amount}. Il faut une plaque plus lâche."
    text = f"Réglage trouvé : {amount}."
    if line["recheck"]:
        text += f" À réessayer : {', '.join(line['recheck'])}, qui contredit les autres."
    return text


def _next(run: Run, series: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    """Plaque à imprimer ensuite, une fois celle-ci entièrement jugée."""
    if any(line["verdict"] in ("missing", "implausible") for line in series.values()):
        return None
    adjusted = [line for name, line in series.items() if name in OFFSET_DESCRIPTIONS]
    if any(line["verdict"] != "found" for line in adjusted):
        return {
            "model": run.model, "fine": False,
            "why": "Le bon réglage est hors de cette plaque. La suivante part de la dernière "
            "valeur essayée.",
        }  # fmt: skip
    if any(line["step"] > FINE_ENOUGH for line in adjusted) and not run.fine:
        return {
            "model": run.model, "fine": True,
            "why": "Une série fine, au centième de millimètre, autour des réglages trouvés.",
        }  # fmt: skip
    if run.model == "M4":
        uneven = series["repeat"]["verdict"] == "uneven"
        return (
            {"model": "M1", "fine": True, "why": "Pour reprendre les tenons et les tubes."}
            if uneven
            else None
        )
    if run.model == "M1":
        return {
            "model": "M4", "fine": False,
            "why": "Vingt pièces identiques, pour vérifier que le résultat se répète.",
        }  # fmt: skip
    return None


def _plates(desk: PrintDesk, plan: FabricationPlan) -> list[dict[str, Any]]:
    return [
        {
            "number": p.number,
            "done": desk.done(plan, p.number),
            "error": p.error,
            "seconds": p.sliced.seconds if p.sliced else None,
        }
        for p in plan.plates
    ]


def describe(store: Store, version: Version) -> dict[str, Any]:
    """Une plaque, ses notes et ce qu'on en déduit."""
    desk = PrintDesk(store)
    run, notes = load_run(store, version), ratings(store, version)
    series = _series(run, notes)
    profile = _compute(store, run.profile, run.filament)
    plan = fabrication.load(store, version)
    work = fabrication.work_state(store, version)
    if (work is None or work["status"] == "ready") and plan is None:
        work = {"status": "failed", "error": "plateaux absents : refaire la plaque"}
    return {
        "project": version.project_id,
        "version": version.number,
        "created_at": version.created_at,
        "model": run.model,
        "title": MODEL_TITLES[run.model],
        "color": run.color,
        "color_value": run.color_value,
        "fine": run.fine,
        "work": work or {"status": "ready"},
        "plates": _plates(desk, plan) if plan else [],
        "printed": printed(store, version),
        "series": [
            {
                "variable": variable,
                "label": LABELS[variable],
                "test": coupons[0].test,
                "told": _told(variable, series[variable]),
                **series[variable],
                "coupons": [
                    {
                        "code": c.code,
                        "name": c.name,
                        "feel": _FEEL_OF.get(notes.get(c.code, {}).get("feel")),  # type: ignore[arg-type]
                        "length_mm": notes.get(c.code, {}).get("length_mm"),
                        "width_mm": notes.get(c.code, {}).get("width_mm"),
                        "note": notes.get(c.code, {}).get("note", ""),
                        **(
                            {"wanted_mm": [c.length_mm, c.width_mm]}
                            if variable == "shrink"
                            else {"test": c.test}
                            if variable == "shape"
                            else {}
                        ),
                    }
                    for c in coupons
                ],
            }
            for variable in series
            for coupons in [[c for c in run.coupons if c.variable == variable]]
        ],
        "profile": {
            "id": profile.id,
            "ready": profile.status == "calibré",
            "active": store.active_calibration() == profile.id,
            "offsets": [
                {"label": LABELS[name], "mm": value, "meaning": OFFSET_DESCRIPTIONS[name]}
                for name, value in profile.fabrication.offsets.model_dump().items()
                if value
            ],
            "shrink_percent": profile.fabrication.xy_shrink_percent,
        },
        "next": _next(run, series),
    }


def summary(store: Store) -> dict[str, Any]:
    """Toutes les plaques, les plus récentes d'abord, et le réglage en service."""
    lines = []
    for version, run in reversed(runs(store)):
        notes = ratings(store, version)
        lines.append(
            {
                "project": version.project_id,
                "version": version.number,
                "created_at": version.created_at,
                "model": run.model,
                "color": run.color,
                "color_value": run.color_value,
                "fine": run.fine,
                "rated": len(notes),
                "coupons": len(run.coupons),
            }
        )
    counts = Counter(line["model"] for line in lines)
    active = store.active_calibration()
    return {
        "runs": lines,
        "active": active,
        "active_color": next((r.color for _, r in runs(store) if r.profile == active), None),
        "models": [
            {"model": name, "title": title, "runs": counts[name]}
            for name, title in MODEL_TITLES.items()
        ],
        "filament": load_filament("abs_generic").name,
    }
