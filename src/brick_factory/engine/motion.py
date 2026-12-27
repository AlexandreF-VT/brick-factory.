"""Modèles qui bougent : roues, tourelle, couvercle et hélice, placés tout seuls.

Le mécanisme est posé d'abord (briques Technic percées, axe, charnière, plateau tournant) ;
le moteur remplit ensuite le reste de la forme autour, en laissant vide ce qui doit tourner.
Ce qui bouge est noté dans ``motion.json`` : la visionneuse s'en sert pour l'animer.

Repère des calculs : cellules d'un tenon sur un tenon sur une plaque, X vers la droite, Y vers
le fond, Z vers le haut. ``motion.json`` est dans le repère LDraw (LDU, Y vers le bas).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field

from brick_factory.engine.form import ANY, FINE, Form
from brick_factory.engine.generate import (
    Generated,
    Options,
    bricks_of,
    connected,
    draw,
    hollowed,
    save,
    shared_volume,
    size_mm,
    solve,
    source_meshes,
)
from brick_factory.engine.layout import BAND, Layout, Placed
from brick_factory.errors import BrickFactoryError
from brick_factory.parts.catalog import get
from brick_factory.parts.placement import PLATE_LDU, STUD_LDU, Transform
from brick_factory.parts.spec import Family, PartSpec
from brick_factory.project.model import Brick

if TYPE_CHECKING:
    import numpy as np
    import trimesh

    from brick_factory.project.store import Store, Version
    from brick_factory.sources.ldraw_geometry import LDrawLibrary

MOTION_FILE = "motion.json"

Kind = Literal["roues", "tourelle", "couvercle", "hélice"]
KINDS: tuple[Kind, ...] = ("roues", "tourelle", "couvercle", "hélice")
ABOUT: dict[str, str] = {
    "roues": "deux essieux Technic : le modèle roule",
    "tourelle": "le haut tourne sur le bas, sur un plateau tournant",
    "couvercle": "le haut s'ouvre vers l'arrière, sur des charnières",
    "hélice": "deux pales croisées tournent à l'avant, sur un axe",
}

#: Hauteur du trou d'une brique Technic au-dessus de son dessous, en LDU.
HOLE_LDU = 14.0
#: Jeu entre une pièce qui tourne et la paroi, en LDU (0,4 mm).
_GAP = 1.0
#: Moyeu : brique ronde 2×2, percée en croix.
_HUB = "round_brick_2x2"
_HUB_LDU = 24.0
#: Longueurs d'axe, en tenons, qui dépassent d'un tenon de chaque côté de la caisse.
_BODY_WIDTHS = (2, 3, 4, 6, 8, 10)
#: Une caisse plus large cacherait les roues trop loin sous elle.
_MAX_WIDTH = 14
_BLADES = (12, 10, 8, 6, 4)
_LID_ANGLES = range(5, 111, 5)
#: Moteur M des LEGO Power Functions (58120) : place à réserver, axe au milieu.
_MOTOR_ROOM = (4, 7, 8)
_MOTOR_BELOW = 2
_MOTOR = "moteur M LEGO Power Functions (pièce 58120), avec son boîtier de piles"

Vector = tuple[float, float, float]


class Part(BaseModel):
    """Pièces qui tournent ensemble autour d'un axe (repère LDraw, LDU)."""

    origin: Vector
    axis: Vector
    pieces: list[int]
    """Rangs dans la liste des briques, à partir de 0."""


class Joint(BaseModel):
    name: str
    kind: Kind
    range: tuple[float, float] | None = None
    """Débattement en degrés ; ``None`` : tour complet, sans fin."""
    parts: list[Part]


class Motion(BaseModel):
    joints: list[Joint]
    to_buy: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)

    def resting(self) -> set[int]:
        """Pièces d'un couvercle, posé sur les parois quand il est fermé."""
        lids = [j for j in self.joints if j.kind == "couvercle"]
        return {n for joint in lids for part in joint.parts for n in part.pieces}


class Mechanism(BaseModel):
    """Réglages demandés."""

    kind: Kind
    level: float | None = Field(None, ge=0.05, le=0.95)
    """Hauteur de la coupure (tourelle, couvercle) ou de l'axe (hélice), en part du modèle."""
    motor: bool = False
    """Hélice : garder la place d'un moteur du commerce."""


@dataclass
class _Build:
    """Pièces trouvées ; ``moving`` : partie mobile de chaque pièce, ou -1."""

    form: Form
    bricks: list[Brick] = field(default_factory=list)
    moving: list[int] = field(default_factory=list)
    parts: list[tuple[Vector, Vector]] = field(default_factory=list)
    range: tuple[float, float] | None = None
    to_buy: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    good: float = 0.0
    total: float = 0.0

    def add(self, bricks: list[Brick], part: int = -1) -> None:
        self.bricks += bricks
        self.moving += [part] * len(bricks)

    def measure(self, layout: Layout, form: Form, solid: np.ndarray) -> None:
        common, union = shared_volume(layout, form, solid)
        self.good += common
        self.total += union


def animate(
    meshes: list[trimesh.Trimesh], options: Options, wanted: Mechanism
) -> tuple[Generated, Motion]:
    """Met une forme en briques autour d'un mécanisme."""
    if wanted.motor and wanted.kind != "hélice":
        raise BrickFactoryError("la place d'un moteur n'est prévue que pour une hélice")
    make: Callable[[list[trimesh.Trimesh], Options, Mechanism], _Build] = {
        "roues": _wheels,
        "tourelle": _turret,
        "couvercle": _lid,
        "hélice": _spinner,
    }[wanted.kind]
    made = make(meshes, options, wanted)
    # Même ordre que dans la version enregistrée, triée par étape : les rangs restent justes.
    order = sorted(range(len(made.bricks)), key=lambda n: made.bricks[n].step)
    bricks = [made.bricks[n] for n in order]
    groups: list[list[int]] = [[] for _ in made.parts]
    for rank, n in enumerate(order):
        if made.moving[n] >= 0:
            groups[made.moving[n]].append(rank)
    joint = Joint(
        name=wanted.kind,
        kind=wanted.kind,
        range=made.range,
        parts=[
            Part(origin=origin, axis=axis, pieces=pieces)
            for (origin, axis), pieces in zip(made.parts, groups, strict=True)
        ],
    )
    used = {b.color for b in bricks}
    result = Generated(
        bricks=bricks,
        size_mm=size_mm(made.form),
        fidelity=round(made.good / made.total, 3) if made.total else 0.0,
        colors=[c.name for c in made.form.colors if c.code in used],
        warnings=made.form.warnings + made.notes,
    )
    return result, Motion(joints=[joint], to_buy=made.to_buy, notes=made.notes)


# --- Repères ---------------------------------------------------------------------------


def _ldraw(x: float, y: float, z: float) -> Vector:
    """Point ou direction du modèle (LDU, Z vers le haut) dans le repère LDraw."""
    return x, -z + 0.0, y


def aimed(at: Vector, up: Vector) -> Transform:
    """Pièce dont l'origine LDraw est en ``at`` et dont les tenons pointent vers ``up``.

    ``at`` et ``up`` sont dans le repère du modèle, en LDU ; ``up`` est un axe du repère.
    """
    import numpy as np

    down = -np.array(_ldraw(*up))
    helper = np.array([0.0, 1.0, 0.0]) if abs(down[1]) < 0.5 else np.array([1.0, 0.0, 0.0])
    third = np.cross(helper, down)
    matrix = np.stack([helper, down, third], axis=1)
    if np.linalg.det(matrix) < 0:
        matrix[:, 2] *= -1
    numbers = [float(v) + 0.0 for v in (*_ldraw(*at), *matrix.ravel())]
    return tuple(numbers)  # type: ignore[return-value]


def _placed(part: str, color: int, step: int, transform: Transform) -> Brick:
    return Brick(part=part, color=color, step=step, transform=transform)


def _shifted(bricks: list[Brick], z: int, step: int) -> list[Brick]:
    return [b.model_copy(update={"z": b.z + z, "step": b.step + step}) for b in bricks]


def _color(form: Form) -> int:
    """Couleur d'une pièce du mécanisme : une de celles du modèle, la plus sombre."""
    from brick_factory.project.palettes import lightness

    if len(form.colors) == 1:
        return form.colors[0].code
    return min(form.colors, key=lambda c: lightness(c.value)).code


def _contrast(form: Form, bricks: list[Brick]) -> int:
    """Couleur du modèle la plus éloignée de celle qui domine : les pales se voient."""
    from collections import Counter

    from brick_factory.project.palettes import lightness

    main = Counter(b.color for b in bricks).most_common(1)[0][0]
    body = next(c for c in form.colors if c.code == main)
    others = [c for c in form.colors if c is not body] or [body]
    return max(others, key=lambda c: abs(lightness(c.value) - lightness(body.value))).code


def _common(form: Form, region: np.ndarray) -> int:
    """Teinte la plus fréquente d'une zone."""
    import numpy as np

    seen = region[region != ANY]
    seen = seen if seen.size else form.tint[form.tint != ANY]
    return int(np.bincount(seen).argmax()) if seen.size else 0


def _cut(form: Form, low: int, high: int) -> Form:
    """Tranche de la forme entre deux hauteurs, en un seul morceau."""
    import numpy as np

    full, dropped = connected(form.full[:, :, low:high])
    piece = Form(
        full=full,
        tint=np.where(full, form.tint[:, :, low:high], ANY).astype(form.tint.dtype),
        fine=form.fine[:, :, low * FINE[2] : high * FINE[2]],
        colors=form.colors,
    )
    if dropped > 0.2 * full.sum():
        raise BrickFactoryError(
            "coupée à cette hauteur, la forme tombe en plusieurs morceaux : essayer une autre "
            "hauteur"
        )
    return piece


def _solved(
    form: Form,
    solid: np.ndarray,
    options: Options,
    fixed: list[Placed],
    made: _Build,
    outside: np.ndarray | None = None,
) -> list[Brick]:
    """Pièces d'une partie. ``outside`` : la même, sans son creux ouvert, pour la mesure."""
    load, layout, notes = solve(form, solid, options, fixed=fixed)
    if load > 1:
        made.notes.append("une partie est fragile : la remplir (sans creux) ou l'agrandir")
    made.notes += [n for n in notes if n not in made.notes]
    made.measure(layout, form, solid if outside is None else outside)
    return [
        brick
        for brick, piece in zip(bricks_of(layout, form.colors), _ordered(layout), strict=True)
        if piece.spec.name != _HOLD
    ]


def _ordered(layout: Layout) -> list[Placed]:
    return sorted(layout.pieces.values(), key=lambda p: (p.z, p.y, p.x))


# --- Roues -----------------------------------------------------------------------------


def _wheels(meshes: list[trimesh.Trimesh], options: Options, wanted: Mechanism) -> _Build:
    import numpy as np

    form, floor, box = _rolling_form(meshes, options)
    left, right, front, back = box
    width = right - left
    # Dès 6 tenons de large, les roues rentrent d'un tenon sous la caisse.
    limit = width - 2 if width >= 6 else width
    inner = max(w for w in _BODY_WIDTHS if w <= limit and (width - w) % 2 == 0)
    wall_a = left + (width - inner) // 2
    wall_b = wall_a + inner - 1

    # Une hauteur de brique sous la caisse : le châssis, qui porte les briques percées.
    base = form.full[:, :, floor]
    chassis = np.repeat(base[:, :, None], BAND, axis=2)
    shade = _common(form, form.tint[:, :, floor])
    under = np.where(chassis, shade, ANY).astype(form.tint.dtype)
    body = form.full[:, :, floor:]
    solid = np.concatenate([chassis, body], axis=2)
    tint = np.concatenate([under, form.tint[:, :, floor:]], axis=2)
    fine = np.concatenate(
        [
            np.repeat(np.repeat(np.repeat(chassis, FINE[0], 0), FINE[1], 1), FINE[2], 2),
            form.fine[:, :, floor * FINE[2] :],
        ],
        axis=2,
    )
    inside = hollowed(body) if options.hollow else body
    inside[:, :, :2] = body[:, :, :2]  # deux plaques pleines lient le châssis à la caisse
    full = np.concatenate([chassis, inside], axis=2)

    length = back - front
    long = length >= 9
    spec = get("technic_brick_1x4" if long else "technic_brick_1x2")
    half = spec.studs_y // 2
    offset = max(2, round(0.22 * length))
    axles = (front + offset, back - offset)
    if axles[1] - axles[0] < max(3, 2 * half):
        raise BrickFactoryError(
            "modèle trop court pour deux essieux : l'agrandir (au moins 7 tenons de long)"
        )
    clear = np.zeros(full.shape, dtype=bool)
    fixed = []
    for axle in axles:
        rows = slice(axle - 1, axle + 1)
        clear[wall_a + 1 : wall_b, rows, :BAND] = True  # passage de l'axe
        arch = slice(max(0, axle - 2), axle + 2)
        for side in (slice(0, wall_a), slice(wall_b + 1, None)):
            clear[side, arch, : BAND + 2] = True  # la roue et un peu d'air
        for wall in (wall_a, wall_b):
            area = (wall, slice(axle - half, axle + half), slice(0, BAND))
            full[area] = solid[area] = True
            tint[area] = shade
            fixed.append(Placed(spec, wall, axle - half, 0, 1, 2 * half, 0, shade))
    full &= ~clear
    solid &= ~clear
    tint = np.where(full, tint, ANY).astype(tint.dtype)
    made = _Build(Form(full, tint, fine, form.colors, form.warnings, clear))
    made.add(_solved(made.form, solid, options, fixed, made))

    dark = _color(form)
    rod = get(f"technic_axle_{inner + 2}")
    outer = (wall_a * STUD_LDU - _GAP - _HUB_LDU, (wall_b + 1) * STUD_LDU + _GAP + _HUB_LDU)
    for axle in axles:
        part = len(made.parts)
        y = axle * STUD_LDU
        # Couché sur X, un axe occupe une rangée d'un tenon centrée sur le trou.
        bar = Brick(part=rod.part_id, color=dark, x=wall_a - 1, y=axle - 0.5, z=1, rot=90, step=2)
        tires = [
            _placed(_HUB, dark, 3, aimed((x, y, HOLE_LDU), (way, 0, 0)))
            for x, way in zip(outer, (-1.0, 1.0), strict=True)
        ]
        made.add([bar, *tires], part)
        made.parts.append((_ldraw(0, y, HOLE_LDU), _ldraw(1, 0, 0)))
    return made


def _rolling_form(
    meshes: list[trimesh.Trimesh], options: Options
) -> tuple[Form, int, tuple[int, int, int, int]]:
    """Forme allongée sur Y, hauteur du plancher, et contour de celui-ci.

    La largeur est ajustée d'un tenon ou deux pour que les roues soient symétriques.
    """
    import numpy as np

    found = None
    for change in (0, 1, -1, 2, -2):
        size = options.size + change
        if not 4 <= size <= 100:
            continue
        form = draw(meshes, options.model_copy(update={"size": size}))
        if form.full.shape[0] > form.full.shape[1]:
            form.full, form.tint, form.fine = (
                np.rot90(a).copy() for a in (form.full, form.tint, form.fine)
            )
        areas = form.full.sum(axis=(0, 1))
        half = max(1, len(areas) // 2)
        # Des roues dessinées sous la caisse sont remplacées par les vraies.
        floor = int(np.argmax(areas[:half] >= 0.6 * areas.max())) if half else 0
        if areas[floor] < 0.6 * areas.max():
            floor = 0
        base = form.full[:, :, floor]
        xs, ys = np.flatnonzero(base.any(axis=1)), np.flatnonzero(base.any(axis=0))
        box = (int(xs[0]), int(xs[-1]) + 1, int(ys[0]), int(ys[-1]) + 1)
        width = box[1] - box[0]
        found = (form, floor, box)
        if width > _MAX_WIDTH:
            raise BrickFactoryError(
                f"trop large pour un essieu : {width} tenons (au plus {_MAX_WIDTH}) ; réduire la "
                "taille"
            )
        if width in (2, 3, 5) or (width >= 4 and width % 2 == 0):
            if floor:
                form.warnings.append("les roues dessinées sont remplacées par de vraies roues")
            return found
    raise BrickFactoryError("modèle trop étroit pour des roues : l'agrandir")


# --- Tourelle et couvercle -------------------------------------------------------------

_HOLD = "mécanisme"


def _hold(x: int, y: int, z: int, size: tuple[int, int], plates: int, tint: int) -> Placed:
    """Place prise par un mécanisme : porte des tenons, se pose sur des tenons."""
    spec = PartSpec(Family.BRICK, *size, plates=plates, name=_HOLD)
    return Placed(spec, x, y, z, *size, 0, tint)


def _levels(height: int, wanted: float | None, low: float, high: float) -> Iterator[int]:
    """Hauteurs de coupe possibles, de la préférée à la plus éloignée."""
    first, last = max(BAND, math.ceil(low * height)), min(height - 2, int(high * height))
    target = round((wanted if wanted is not None else (low + high) / 2) * height)
    if wanted is not None:
        first, last = BAND, height - 2
    yield from sorted(range(first, last + 1), key=lambda z: abs(z - target))


def _turret(meshes: list[trimesh.Trimesh], options: Options, wanted: Mechanism) -> _Build:
    import numpy as np

    form = draw(meshes, options)
    full, height = form.full, form.full.shape[2]
    areas = full.sum(axis=(0, 1))
    options_z = list(_levels(height, wanted.level, 0.25, 0.8))
    if wanted.level is None:  # là où la forme est la plus fine : cou, pied, tourelle
        options_z.sort(key=lambda z: (min(areas[z - 1], areas[z]), -z))
    for level in options_z:
        spot = _pivot(full, level)
        if spot is not None:
            break
    else:
        raise BrickFactoryError(
            "aucun endroit assez large pour un plateau tournant (2 × 2 tenons) : agrandir le modèle"
        )
    x, y = spot
    made = _Build(form)
    for part, piece in enumerate((_cut(form, 0, level), _cut(form, level, height))):
        solid = piece.full.copy()
        if options.hollow:
            piece.full = hollowed(piece.full)
        z = 0 if part else level - 1
        if not solid[x : x + 2, y : y + 2, z].all():
            raise BrickFactoryError("la forme est coupée au mauvais endroit : changer la hauteur")
        bricks = _solved(piece, solid, options, [], made)
        if part:
            top = max(b.step for b in made.bricks) + 1
            bricks = _shifted(bricks, level + 1, top)
        made.add(bricks, part - 1)
    dark = _color(form)
    at = ((x + 1) * STUD_LDU, (y + 1) * STUD_LDU, (level + 1) * PLATE_LDU)
    step = max(b.step for b, m in zip(made.bricks, made.moving, strict=True) if m < 0) + 1
    flat = aimed(at, (0.0, 0.0, 1.0))
    made.add([_placed("3680", dark, step, flat)])
    made.add([_placed("3679", dark, step, flat)], 0)
    made.parts.append((_ldraw(at[0], at[1], 0), _ldraw(0, 0, 1)))
    above = np.argwhere(full[:, :, level:])
    lean = np.abs(above[:, :2].mean(axis=0) + 0.5 - (x + 1, y + 1)).max()
    if lean > 1:
        made.notes.append("le haut est décentré sur son plateau : il peut pencher")
    return made


def _pivot(full: np.ndarray, level: int) -> tuple[int, int] | None:
    """Coin d'un carré de 2 × 2 plein dessous et dessus, au plus près du poids du haut."""
    import numpy as np

    both = full[:, :, level - 1] & full[:, :, level]
    square = both[:-1, :-1] & both[1:, :-1] & both[:-1, 1:] & both[1:, 1:]
    spots = np.argwhere(square)
    if not len(spots):
        return None
    middle = np.argwhere(full[:, :, level:])[:, :2].mean(axis=0) - 0.5
    x, y = spots[np.abs(spots - middle).sum(axis=1).argmin()]
    return int(x), int(y)


def _lid(meshes: list[trimesh.Trimesh], options: Options, wanted: Mechanism) -> _Build:
    import numpy as np

    form = draw(meshes, options)
    height = form.full.shape[2]
    for level in _levels(height, wanted.level, 0.4, 0.8):
        place = _hinge_row(form.full, level)
        if place is not None:
            break
    else:
        raise BrickFactoryError(
            "pas de bord arrière assez droit pour une charnière : agrandir le modèle, ou choisir "
            "une autre hauteur"
        )
    row, start, end = place
    if form.full[:, row + 1 :].any():
        form.warnings.append("ce qui dépassait derrière la charnière est retiré")
        form.full[:, row + 1 :] = False
        form.tint[:, row + 1 :] = ANY
        form.fine[:, (row + 1) * FINE[1] :] = False
    corners = [start] if end - start < 4 else [start, end - 2]

    made = _Build(form)
    base = _cut(form, 0, level)
    solid = outside = base.full.copy()
    if options.hollow:  # une boîte : le creux est ouvert vers le haut
        tall = np.concatenate([base.full, np.repeat(base.full[:, :, -1:], 9, axis=2)], axis=2)
        core = tall & ~hollowed(tall, pillars=False)
        base.full = base.full & ~core[:, :, :level]
        solid = base.full.copy()
    # En s'ouvrant, l'arrière du couvercle descend : entre les charnières, la base s'arrête
    # deux plaques plus bas.
    base.clear = np.zeros(base.full.shape, dtype=bool)
    base.clear[:, row, level - 2 :] = True
    fixed = []
    for x in corners:
        base.clear[x : x + 2, row] = False
    base.full &= ~base.clear
    solid &= ~base.clear
    for x in corners:
        area = (slice(x, x + 2), row, slice(level - BAND, level))
        base.full[area] = solid[area] = True
        shade = _common(form, base.tint[area])
        fixed.append(_hold(x, row, level - BAND, (2, 1), BAND, shade))
    # Dessus lisse, pour que le couvercle se soulève sans s'emboîter.
    smooth = options.model_copy(update={"finish": "smooth", "hollow": False})
    made.add(_solved(base, solid, smooth, fixed, made, outside))

    lid = _cut(form, level, height)
    whole = lid.full.copy()
    for x in corners:
        if not whole[x : x + 2, row, 0].all():
            raise BrickFactoryError("la forme est coupée au mauvais endroit : changer la hauteur")
    if options.hollow:
        lid.full = hollowed(lid.full)
    step = max(b.step for b in made.bricks) + 1
    made.add(_shifted(_solved(lid, whole, options, [], made), level, step), 0)

    dark = _color(form)
    middle = (row + 0.5) * STUD_LDU
    for x in corners:
        at = aimed(((x + 1) * STUD_LDU, middle, level * PLATE_LDU), (0.0, 0.0, 1.0))
        # Charnière : 3937 (bas) et 3938 (haut) partagent la même origine.
        flat: Transform = (*at[:3], 1, 0, 0, 0, 1, 0, 0, 0, 1)
        made.add([_placed("3937", dark, step - 1, flat)])
        made.add([_placed("3938", dark, step - 1, flat)], 0)
    hinge = level * PLATE_LDU - 10
    made.parts.append((_ldraw(0, middle, hinge), _ldraw(-1, 0, 0)))
    walls = base.full.copy()
    for x in corners:  # la charnière, elle, se plie
        walls[x : x + 2, row, level - BAND :] = False
    angle = _opening(whole, walls, level, middle, hinge)
    if angle < 30:
        raise BrickFactoryError(
            f"le couvercle ne s'ouvrirait que de {angle}° : choisir une autre hauteur"
        )
    made.range = (0.0, float(angle))
    return made


def _hinge_row(full: np.ndarray, level: int) -> tuple[int, int, int] | None:
    """Rangée la plus reculée où base et couvercle sont pleins sur au moins 4 tenons."""
    import numpy as np

    if level < BAND + 1:
        return None
    both = full[:, :, level - BAND : level + 1].all(axis=2)
    # Le bas doit aussi porter la charnière.
    both &= full[:, :, level - BAND - 1]
    for least in (4, 2):
        for row in range(both.shape[1] - 1, both.shape[1] // 2 - 1, -1):
            cells = np.flatnonzero(both[:, row])
            if not len(cells):
                continue
            runs = np.split(cells, np.flatnonzero(np.diff(cells) > 1) + 1)
            best = max(runs, key=len)
            if len(best) >= least:
                return row, int(best[0]), int(best[-1]) + 1
    return None


def _opening(lid: np.ndarray, base: np.ndarray, level: int, y: float, z: float) -> int:
    """Angle d'ouverture du couvercle avant qu'il ne touche la base, en degrés."""
    import numpy as np

    cells = np.argwhere(lid)
    unit = np.array([STUD_LDU, STUD_LDU, PLATE_LDU])
    inset = np.array([[i, j, k] for i in (0.2, 0.8) for j in (0.2, 0.8) for k in (0.2, 0.8)])
    points = ((cells[:, None, :] + inset[None]) * unit).reshape(-1, 3)
    points[:, 2] += level * PLATE_LDU
    reached = 0
    for angle in _LID_ANGLES:
        turn = math.radians(angle)
        dy, dz = points[:, 1] - y, points[:, 2] - z
        # L'avant (y plus petit) monte, l'arrière descend.
        moved_y = y + dy * math.cos(turn) + dz * math.sin(turn)
        moved_z = z - dy * math.sin(turn) + dz * math.cos(turn)
        index = np.floor(np.stack([points[:, 0], moved_y, moved_z], axis=1) / unit).astype(int)
        inside = ((index >= 0) & (index < base.shape)).all(axis=1)
        if base[tuple(index[inside].T)].any() or (moved_z < 0).any():
            break
        reached = angle
    return reached


# --- Hélice ----------------------------------------------------------------------------


def _spinner(meshes: list[trimesh.Trimesh], options: Options, wanted: Mechanism) -> _Build:
    import numpy as np

    form = draw(meshes, options)
    solid = form.full.copy()
    spot = _nose(solid, wanted)
    if spot is None:
        what = "le moteur demande un corps d'au moins 8 tenons de large et 12 de profondeur"
        raise BrickFactoryError(
            f"pas de place pour l'hélice et son moteur : {what}"
            if wanted.motor
            else "pas d'endroit assez plat à l'avant pour une hélice : agrandir le modèle"
        )
    x, y, z, span = spot
    if options.hollow:
        form.full = hollowed(form.full)
    clear = np.zeros(solid.shape, dtype=bool)
    clear[x - 1 : x + 1, y + 1, z : z + BAND] = True
    # Le tour de l'axe reste plein : c'est lui qui tient les briques percées.
    around = (slice(max(0, x - 3), x + 3), slice(y, y + 3), slice(max(0, z - 2), z + BAND + 2))
    form.full[around] = solid[around]
    made = _Build(form)
    if wanted.motor:
        room, wall, vent = _motor_room(x, y, z)
        form.full[wall] = solid[wall]
        clear[room] = True
        clear[vent] = True
        made.to_buy.append(_MOTOR)
        made.notes.append(
            "place réservée au moteur M derrière l'hélice : l'y poser pendant le montage, câble "
            "vers l'arrière ; il s'achète, il ne s'imprime pas"
        )
    spec = get("technic_brick_1x2")
    fixed = []
    for row in (y, y + 2):
        area = (slice(x - 1, x + 1), row, slice(z, z + BAND))
        form.full[area] = True
        shade = _common(form, form.tint[area])
        form.tint[area] = shade
        fixed.append(Placed(spec, x - 1, row, z, 2, 1, 90, shade))
    form.full &= ~clear
    solid &= ~clear
    form.tint = np.where(form.full, form.tint, ANY).astype(form.tint.dtype)
    form.clear = clear
    made.add(_solved(form, solid, options, fixed, made))

    dark = _color(form)
    sails = _contrast(form, made.bricks)
    axis_x, axis_z = x * STUD_LDU, z * PLATE_LDU + HOLE_LDU
    face = y * STUD_LDU
    # L'axe dépasse d'un tenon devant ; derrière, il affleure, ou entre dans le moteur.
    rod = get(f"technic_axle_{5 if wanted.motor else 4}")
    last = max(b.step for b in made.bricks)
    ahead = (0.0, -1.0, 0.0)
    ring = face + 1.5 * STUD_LDU
    hub = face - _GAP - _HUB_LDU
    made.add(
        [
            Brick(part=rod.part_id, color=dark, x=x - 0.5, y=y - 1, z=z + 1, rot=0, step=last),
            _placed("3713", dark, last, _lengthwise((axis_x, ring, axis_z))),
            _placed(_HUB, dark, last + 1, aimed((axis_x, hub, axis_z), ahead)),
            *(
                _placed(
                    f"plate_2x{span}",
                    sails,
                    last + 2 + n,
                    _blade((axis_x, hub - (n + 1) * PLATE_LDU, axis_z), upright=bool(n)),
                )
                for n in range(2)
            ),
        ],
        0,
    )
    made.parts.append((_ldraw(axis_x, 0, axis_z), _ldraw(0, -1, 0)))
    return made


def _lengthwise(at: Vector) -> Transform:
    """Bague 3713, dont l'axe LDraw est Z : déjà couchée dans le bon sens."""
    return (*_ldraw(*at), 1, 0, 0, 0, 1, 0, 0, 0, 1)


def _blade(at: Vector, upright: bool) -> Transform:
    """Plaque 2×N à plat contre le moyeu, tenons vers l'avant."""
    origin = _ldraw(*at)
    # Colonnes : la longueur (X LDraw), le dessous vers l'arrière (Z), la largeur.
    if upright:
        return (*origin, 0, 0, 1, 1, 0, 0, 0, 1, 0)
    return (*origin, 1, 0, 0, 0, 0, -1, 0, 1, 0)


def _nose(solid: np.ndarray, wanted: Mechanism) -> tuple[int, int, int, int] | None:
    """Place de l'axe : (x, rangée avant, plaque du bas, longueur des pales)."""
    import numpy as np

    size_x, size_y, size_z = solid.shape
    target = (wanted.level if wanted.level is not None else 0.7) * size_z
    middle = size_x / 2
    first = np.where(solid.any(axis=1), solid.argmax(axis=1), size_y)
    best: tuple[float, tuple[int, int, int, int]] | None = None
    for z in range(1, size_z - BAND + 1):
        for x in range(1, size_x):
            rows = first[x - 1 : x + 1, z : z + BAND]
            y = int(rows.max())
            if y + 3 > size_y or not solid[x - 1 : x + 1, y : y + 3, z : z + BAND].all():
                continue
            # Tenue par le dessous et le dessus, ou au moins le dessous.
            if not solid[x - 1 : x + 1, y : y + 3, z - 1].all():
                continue
            if wanted.motor and not _fits_motor(solid, x, y, z):
                continue
            span = _longest_blade(solid, x, y, z)
            if span is None:
                continue
            cost = 0.5 * abs(z + 1.75 - target) + 3 * abs(x - middle) - 2 * span + 0.5 * y
            if best is None or cost < best[0]:
                best = cost, (x, y, z, span)
    return best[1] if best else None


def _longest_blade(solid: np.ndarray, x: int, y: int, z: int) -> int | None:
    """Plus longue pale qui tourne sans toucher ni la table ni le devant du modèle."""
    import numpy as np

    center_x, center_z = x * STUD_LDU, z * PLATE_LDU + HOLE_LDU
    ahead = np.argwhere(solid[:, max(0, y - 2) : y].any(axis=1)) if y else np.empty((0, 2))
    near = math.inf
    if len(ahead):
        cell = np.array([STUD_LDU, PLATE_LDU])
        low = ahead * cell
        high = low + cell
        gap = np.maximum(np.maximum(low - (center_x, center_z), (center_x, center_z) - high), 0)
        near = float(np.hypot(*gap.T).min())
    room = min(near, center_z) - 3
    return next((n for n in _BLADES if math.hypot(n * 10, 20) <= room), None)


Area = tuple[slice, slice, slice]


def _motor_room(x: int, y: int, z: int) -> tuple[Area, Area, Area]:
    """Logement du moteur, ses parois, et le passage du câble vers l'arrière."""
    wide, deep, tall = _MOTOR_ROOM
    low = z - _MOTOR_BELOW
    room = (slice(x - wide // 2, x + wide // 2), slice(y + 3, y + 3 + deep), slice(low, low + tall))
    wall = (
        slice(max(0, x - wide // 2 - 2), x + wide // 2 + 2),
        slice(y, y + 5 + deep),
        slice(max(0, low - 3), low + tall + 3),
    )
    vent = (slice(x - 1, x + 1), slice(y + 3 + deep, None), slice(low, low + BAND))
    return room, wall, vent


def _fits_motor(solid: np.ndarray, x: int, y: int, z: int) -> bool:
    room, _, _ = _motor_room(x, y, z)
    low = tuple(s.start - 1 for s in room)
    high = tuple(s.stop + 1 for s in room)
    if min(low) < 0 or any(h > n for h, n in zip(high, solid.shape, strict=True)):
        return False
    around = tuple(slice(a, b) for a, b in zip(low, high, strict=True))
    return bool(solid[around].all())


# --- Versions --------------------------------------------------------------------------


def animate_version(
    store: Store,
    project: str,
    wanted: Mechanism,
    version: int | None = None,
    *,
    size: int | None = None,
    library: LDrawLibrary | None = None,
) -> tuple[Version, Generated, Motion]:
    """Refait un modèle avec un mécanisme, comme nouvelle version."""
    from brick_factory.engine.variants import origin

    if library is None:
        raise BrickFactoryError(
            "les pièces de mécanisme viennent de la bibliothèque LDraw : uv run bf setup ldraw"
        )
    start = store.version(project, version)
    base = origin(store, start)
    values = base.options.model_dump() | ({"size": size} if size else {})
    meshes, options = source_meshes(store, base.source, Options.model_validate(values))
    result, motion = animate(meshes, options, wanted)
    note = f"Qui bouge ({wanted.kind}) : {ABOUT[wanted.kind]}"
    saved = save(
        store, start.project_id, result, options, base.source, note, library,
        more={"motion": wanted.model_dump()},
        files={MOTION_FILE: motion.model_dump_json(indent=1)},
    )  # fmt: skip
    return saved, result, motion


def load(store: Store, version: Version) -> Motion | None:
    """Ce qui bouge dans cette version."""
    text = store.load_files(version, [MOTION_FILE]).get(MOTION_FILE)
    return Motion.model_validate_json(text) if text else None
