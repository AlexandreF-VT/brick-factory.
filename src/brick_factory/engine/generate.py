"""D'une forme 3D à un modèle en briques : essais, choix du meilleur, bilan."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Literal, cast

from pydantic import BaseModel, ConfigDict, Field

from brick_factory.checks.assembly import assemble
from brick_factory.checks.stability import stability
from brick_factory.engine.adjust import adjust, drop_dust
from brick_factory.engine.form import (
    ANY,
    CELL_MM,
    FINE,
    MAX_SIZE,
    MIN_SIZE,
    Form,
    build_form,
    load_mesh,
)
from brick_factory.engine.layout import BAND, Layout, slope_mask
from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.parts.colors import Color, palette, resolve_color
from brick_factory.parts.placement import Quarter
from brick_factory.parts.spec import Family
from brick_factory.project.model import MAX_BRICKS, Brick, place

if TYPE_CHECKING:
    from collections.abc import Sequence

    import numpy as np
    import trimesh

    from brick_factory.engine.sketch import Volume
    from brick_factory.project.store import Store, Version
    from brick_factory.sources.ldraw_geometry import LDrawLibrary

#: Teintes proposées par défaut : celles que l'on trouve couramment en filament ABS.
ABS_COLORS = (
    "noir", "blanc", "gris clair", "gris foncé", "rouge", "bleu", "vert", "jaune", "orange",
    "marron", "beige", "bleu clair", "vert clair", "rose", "violet",
)  # fmt: skip


#: Fichier joint à la version : d'où vient la forme, et les réglages.
GENERATION_FILE = "generation.json"


#: Effort accepté sur le tenon le plus chargé (1 = il lâche), et nombre d'essais contrôlés.
_SAFE_LOAD = 0.7
_CHECKED = 2
#: Calcul non terminé : mieux qu'un modèle qui se déboîte, moins bien qu'un modèle sûr.
_UNKNOWN_LOAD = 1.0


Ratio = Annotated[float, Field(ge=0.2, le=5)]


class Options(BaseModel):
    """Réglages de la décomposition."""

    model_config = ConfigDict(extra="forbid")

    size: int = Field(24, ge=MIN_SIZE, le=MAX_SIZE)
    """Plus grande dimension du modèle, en tenons (1 tenon = 8 mm)."""
    color: str | None = None
    """Couleur unique ; sinon celles du fichier."""
    colors: list[str] | None = None
    """Teintes autorisées ; sinon ``ABS_COLORS``."""
    max_colors: int = Field(6, ge=1, le=15)
    slopes: bool = True
    finish: Literal["studs", "smooth"] = "studs"
    """``studs`` : tenons apparents ; ``smooth`` : dessus couvert de tuiles."""
    hollow: bool = True
    up: Literal["auto", "y", "z"] = "auto"
    turn: float | Literal["auto"] = 0.0
    """Rotation autour de la verticale, en degrés ; ``auto`` aligne l'objet sur la grille."""
    stretch: tuple[Ratio, Ratio, Ratio] = (1.0, 1.0, 1.0)
    """Correction des proportions : largeur, profondeur, hauteur."""
    trim: float = Field(0.0, ge=0, le=0.8)
    """Part de la hauteur retirée en bas (socle, table)."""
    seal: bool = False
    """Forme reconstruite : retirer la poussière et remplir les coquilles."""
    tries: int = Field(4, ge=1, le=20)


@dataclass
class Generated:
    bricks: list[Brick]
    size_mm: tuple[float, float, float]
    fidelity: float
    """Volume commun entre la forme et les briques, sur leur volume total (1 = parfait)."""
    colors: list[str]
    warnings: list[str] = field(default_factory=list)


def generate_file(path: Path, options: Options) -> Generated:
    """Décompose un fichier 3D (STL, OBJ, PLY, GLB…)."""
    return generate(load_mesh(path, options.up), options)


def generate(meshes: list[trimesh.Trimesh], options: Options) -> Generated:
    """Décompose une forme (Z vers le haut) en briques."""
    allowed = [resolve_color(c) for c in options.colors or ABS_COLORS]
    single = resolve_color(options.color) if options.color else None
    notes: list[str] = []
    if options.seal:
        meshes, dust = drop_dust(meshes)
        if dust:
            notes.append(f"{dust} petit(s) morceau(x) isolé(s) de la reconstruction retiré(s)")
    meshes, angle = adjust(meshes, options.turn, options.stretch, options.trim)
    if options.turn == "auto" and angle:
        notes.append(f"forme tournée de {angle:g}° pour suivre la grille")
    form = build_form(meshes, options.size, allowed, options.max_colors, single, options.seal)
    form.warnings[:0] = notes
    kept, dropped = _connected(form.full)
    if dropped:
        form.full, form.tint = kept, _where(kept, form.tint)
        form.warnings.append(
            f"{dropped} cellules détachées du reste de la forme ne sont pas construites"
        )
    solid = form.full.copy()
    if options.hollow:
        form.full = _hollow(form.full)

    attempts = [_attempt(form, solid, n, options) for n in range(options.tries)]
    attempts.sort(key=lambda layout: _rank(layout, form, solid))
    best: tuple[float, Layout, list[str]] | None = None
    for layout in attempts[:_CHECKED]:
        found = _finish(layout, form)
        if best is None or found[0] < best[0]:
            best = found
        if best[0] <= _SAFE_LOAD:
            break
    assert best is not None
    if best[0] > _SAFE_LOAD and options.hollow:
        form.full = solid.copy()
        load, layout, notes = _finish(_attempt(form, solid, attempts[0].seed, options), form)
        if load < best[0]:
            notes.append("intérieur plein : creux, le modèle aurait été trop fragile")
            best = load, layout, notes
    _, layout, notes = best
    warnings = form.warnings + notes
    x, y, z = (float(n * c) for n, c in zip(form.full.shape, CELL_MM, strict=True))
    return Generated(
        bricks=_bricks(layout, form.colors),
        size_mm=(round(x, 1), round(y, 1), round(z, 1)),
        fidelity=round(_fidelity(layout, form, solid), 3),
        colors=[c.name for c in form.colors],
        warnings=warnings,
    )


def _finish(layout: Layout, form: Form) -> tuple[float, Layout, list[str]]:
    """Dernières réparations ; renvoie l'effort du tenon le plus chargé et les remarques."""
    layout.repair(rounds=120)
    added = layout.reinforce()
    warnings = []
    if added:
        warnings.append(f"{added} plaque(s) ajoutée(s) pour relier des parties isolées")
    lost = layout.floating()
    if lost:
        count = sum(len(group) for group in lost)
        for group in lost:
            for number in group:
                layout.remove(number)
        warnings.append(f"{count} pièce(s) retirée(s) : rien ne pouvait les tenir")
    if len(layout.pieces) > MAX_BRICKS:
        raise BrickFactoryError(
            f"{len(layout.pieces)} pièces (maximum {MAX_BRICKS}) : réduire la taille"
        )
    found = stability(assemble(place("essai", _bricks(layout, form.colors))))
    load = _UNKNOWN_LOAD if found.status == "unknown" else found.load
    return load, layout, warnings


def generate_version(
    store: Store,
    project: str,
    options: Options,
    *,
    file: Path | None = None,
    example: str | None = None,
    volumes: Sequence[Volume] | None = None,
    shape: Version | None = None,
    label: str | None = None,
    library: LDrawLibrary | None = None,
) -> tuple[Version, Generated]:
    """Décompose un fichier, un exemple, des volumes simples ou une forme, et l'enregistre.

    ``project`` est créé au besoin. ``label`` : origine du fichier, à noter dans la version.
    """
    import hashlib
    import json

    from brick_factory import shapes
    from brick_factory.engine.samples import sample
    from brick_factory.engine.sketch import build

    if sum(x is not None for x in (file, example, volumes, shape)) != 1:
        raise BrickFactoryError(
            "donner une seule source : fichier, exemple, photos, volumes ou forme"
        )
    try:
        found = store.project(project)
    except NotFoundError:
        found = None
    if found is not None and found.latest:
        shapes.require_bricks(store, store.version(found.id))
    source: dict[str, object]
    if file is not None:
        result = generate_file(file, options)
        source = {"file": file.name, "sha256": hashlib.sha256(_read(file)).hexdigest()}
        origin = label or f"fichier {file.name}"
    elif volumes is not None:
        result = generate(build(volumes), options)
        source = {"volumes": [v.model_dump(mode="json") for v in volumes]}
        origin = f"description, {len(volumes)} volumes"
    elif shape is not None:
        about = shapes.recipe(store, shape)
        result = generate(
            shapes.meshes(store, shape), options.model_copy(update={"seal": about.scan})
        )
        source = {"shape": shape.project_id, "version": shape.number}
        origin = f"{shape.project_id}, version {shape.number}"
    else:
        assert example is not None
        result = generate(sample(example), options)
        source, origin = {"example": example}, f"exemple « {example} »"
    if found is None:
        found = store.create_project(project)
    model = place(found.name, result.bricks, library, library.root if library else None)
    details = {
        "source": source,
        "options": options.model_dump(mode="json"),
        "fidelity": result.fidelity,
        "warnings": result.warnings,
    }
    note = f"Forme en briques ({origin}, {options.size} tenons)"
    files = {GENERATION_FILE: json.dumps(details, ensure_ascii=False, indent=1)}
    version = store.add_version(found.id, model, model.to_ldraw(library), note, files)
    return version, result


def _read(file: Path) -> bytes:
    return file.expanduser().read_bytes()


def _attempt(form: Form, solid: np.ndarray, attempt: int, options: Options) -> Layout:
    layout = Layout(form, attempt % BAND, attempt, tiles=options.finish == "smooth")
    if options.slopes:
        layout.add_slopes(form, solid)
    layout.fill()
    layout.repair(rounds=15)
    return layout


def _rank(layout: Layout, form: Form, solid: np.ndarray) -> tuple[float, ...]:
    """Plus petit = mieux : rien qui flotte, puis fidélité, solidité et économie."""
    floating = sum(len(g) for g in layout.floating())
    loss = 1 - _fidelity(layout, form, solid)
    pieces = len(layout.pieces)
    # 1 % de fidélité vaut 3 % de pièces en plus.
    return floating, 3 * loss + pieces / max(1, form.full.sum()) + len(layout.loose()) / pieces


def _connected(full: np.ndarray) -> tuple[np.ndarray, int]:
    """Garde le plus grand morceau et ceux qui comptent ; renvoie les cellules écartées.

    Des cellules qui ne se touchent que par une arête ne tiennent pas ensemble.
    """
    import numpy as np
    from scipy.ndimage import label

    parts, count = label(full)
    if count <= 1:
        return full, 0
    sizes = np.bincount(parts.ravel())
    sizes[0] = 0
    kept: np.ndarray = parts == int(sizes.argmax())
    return kept, int(full.sum() - kept.sum())


def _where(kept: np.ndarray, tint: np.ndarray) -> np.ndarray:
    import numpy as np

    result: np.ndarray = np.where(kept, tint, ANY).astype(tint.dtype)
    return result


def _hollow(full: np.ndarray) -> np.ndarray:
    """Vide l'intérieur : parois de 2 tenons, planchers d'une brique, piliers de 2 × 2."""
    import numpy as np
    from scipy.ndimage import binary_erosion

    core = binary_erosion(full, structure=np.ones((5, 5, 2 * BAND + 1), dtype=bool))
    pillars = np.zeros(full.shape, dtype=bool)
    for i, j in ((0, 0), (0, 1), (1, 0), (1, 1)):
        pillars[i::8, j::8] = True
    result: np.ndarray = full & (~core | pillars)
    return result


def _fidelity(layout: Layout, form: Form, solid: np.ndarray) -> float:
    """Volume commun / volume total, intérieur compris."""
    import numpy as np

    built = np.repeat(solid | (layout.owner >= 0), FINE[0], axis=0)
    built = np.repeat(np.repeat(built, FINE[1], axis=1), FINE[2], axis=2)
    fx, fy, fz = FINE
    for piece in layout.pieces.values():
        if piece.spec.family not in (Family.SLOPE, Family.SLOPE_INVERTED):
            continue
        mask = slope_mask(piece.spec.family, piece.spec.slope_rows, piece.rot)
        for i in range(piece.width):
            for j in range(piece.depth):
                strip = mask[min(i, mask.shape[0] - 1), min(j, mask.shape[1] - 1)]
                x, y, z = (piece.x + i) * fx, (piece.y + j) * fy, piece.z * fz
                built[x : x + fx, y : y + fy, z : z + BAND * fz] = strip
    union = (built | form.fine).sum()
    return float((built & form.fine).sum() / union) if union else 0.0


def _bricks(layout: Layout, colors: list[Color]) -> list[Brick]:
    """Briques dans l'ordre de montage provisoire : une étape par niveau."""
    # Une pièce cachée prend la teinte la plus employée : moins de changements de bobine.
    counts = Counter(p.tint for p in layout.pieces.values() if p.tint != ANY)
    common = counts.most_common(1)[0][0] if counts else 0
    levels = sorted({p.z for p in layout.pieces.values()})
    step = {z: n for n, z in enumerate(levels, start=1)}
    ordered = sorted(layout.pieces.values(), key=lambda p: (p.z, p.y, p.x))
    known = palette()
    assert all(c.code in known for c in colors)
    return [
        Brick(
            part=p.spec.part_id,
            color=colors[common if p.tint == ANY else p.tint].code,
            x=p.x,
            y=p.y,
            z=p.z,
            rot=cast(Quarter, p.rot),
            step=step[p.z],
        )
        for p in ordered
    ]
