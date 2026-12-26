"""Volume et tenons d'une pièce, pour savoir ce qui se touche et ce qui s'emboîte.

Une :class:`Shape` est une grille de cellules de 2 LDU (0,8 mm) plus la liste des
tenons. Les pièces simples du catalogue sont calculées (aucune donnée à télécharger) ;
les autres sont mesurées dans la bibliothèque LDraw.

Repère : celui de la pièce LDraw, redressé (X, Z, −Y), en LDU, Z vers le haut.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING

from brick_factory.parts.catalog import catalog
from brick_factory.parts.nominal import LDU_MM, NOMINAL
from brick_factory.parts.placement import PLATE_LDU, STUD_LDU, ResolvedPart, grid_transform
from brick_factory.parts.spec import Family, PartSpec
from brick_factory.sources.ldraw_geometry import LDrawFileNotFoundError, LDrawLibrary

if TYPE_CHECKING:
    import numpy as np

CELL = 2.0
STUD_RADIUS = 6.0
STUD_HEIGHT = 4.0
WALL = 4.0
#: Masse volumique de l'ABS, en g/mm³.
ABS_DENSITY = 1.04e-3
#: Au-delà (en LDU), on ne mesure pas la pièce : décor, plaque de base géante…
_MAX_SIDE = 1300.0

#: Pièces dont la forme calculée suffit. Clips, barres, axes et pins sont lus dans
#: LDraw quand la bibliothèque est là : leurs détails font la liaison.
_COMPUTED = frozenset(
    {
        Family.BRICK,
        Family.PLATE,
        Family.TILE,
        Family.ROUND_BRICK,
        Family.ROUND_PLATE,
        Family.ROUND_TILE,
        Family.SLOPE,
        Family.SLOPE_INVERTED,
        Family.CURVED_SLOPE,
        Family.ARCH,
        Family.TECHNIC_BRICK,
        Family.SNOT_BRICK,
    }
)


@dataclass(frozen=True, eq=False)
class Shape:
    """Volume (sans les tenons) et tenons d'une pièce."""

    solid: np.ndarray
    origin: np.ndarray
    """Coin de la grille, en LDU."""
    studs: np.ndarray
    """Base des tenons (n × 3)."""
    directions: np.ndarray
    """Direction de chaque tenon (n × 3, unitaire)."""
    mass: float
    """En grammes."""
    center: np.ndarray
    """Centre de gravité."""
    lower: np.ndarray
    upper: np.ndarray
    """Encombrement du volume, sans les tenons."""
    computed: bool = False
    """Forme calculée (exacte), et non mesurée dans LDraw."""

    def contains(self, points: np.ndarray) -> np.ndarray:
        """Quels points (… × 3) sont dans la matière."""
        import numpy as np

        index = np.floor((points - self.origin) / CELL).astype(np.int64)
        inside = ((index >= 0) & (index < self.solid.shape)).all(axis=-1)
        safe = np.where(inside[..., None], index, 0)
        result: np.ndarray = inside & self.solid[safe[..., 0], safe[..., 1], safe[..., 2]]
        return result

    def contains_deep(self, points: np.ndarray) -> np.ndarray:
        """Quels points sont à plus d'une cellule de la surface."""
        import numpy as np

        result = self.contains(points)
        for step in np.concatenate([np.eye(3), -np.eye(3)]) * CELL:
            result &= self.contains(points + step)
        return result


def _shape(
    solid: np.ndarray,
    origin: np.ndarray,
    studs: np.ndarray,
    directions: np.ndarray,
    mass: float | None = None,
) -> Shape | None:
    import numpy as np

    cells = np.argwhere(solid)
    if len(cells) == 0:
        return None
    if mass is None:
        mass = len(cells) * (CELL * LDU_MM) ** 3 * ABS_DENSITY
    return Shape(
        solid=solid,
        origin=origin,
        studs=studs.reshape(-1, 3),
        directions=directions.reshape(-1, 3),
        mass=mass,
        center=origin + (cells.mean(axis=0) + 0.5) * CELL,
        lower=origin + cells.min(axis=0) * CELL,
        upper=origin + (cells.max(axis=0) + 1) * CELL,
    )


def shape_of(part: ResolvedPart, library: LDrawLibrary | None) -> Shape | None:
    """Forme d'une pièce, ou ``None`` si elle ne peut pas être mesurée."""
    if part.spec is not None and (part.spec.family in _COMPUTED or library is None):
        return computed_shape(part, part.spec)
    return None if library is None else measured_shape(part.ldraw_id, library)


# --- Pièces mesurées dans LDraw --------------------------------------------------

_NOT_A_STUD = re.compile(r"tube|underside|duplo|scala|quatro|extension", re.IGNORECASE)


def _is_stud(name: str, library: LDrawLibrary) -> bool:
    base = name.rsplit("/", 1)[-1]
    if not base.startswith("stu"):
        return False
    if base.startswith("stu2"):  # « ~Moved to 8\\stud… »
        base = "stud" + base[4:]
    title = library.title(base) or ""
    return (
        title.startswith("Stud") and "group" not in title.lower() and not _NOT_A_STUD.search(title)
    )


@lru_cache(maxsize=2)
def stud_names(library: LDrawLibrary) -> frozenset[str]:
    """Primitives LDraw qui dessinent un tenon."""
    names = library.primitive_names("stu")
    found = {name for name in names if _is_stud(name, library)}
    return frozenset(found | {f"8/{n}" for n in found} | {f"48/{n}" for n in found})


def measured_shape(ldraw_id: str, library: LDrawLibrary) -> Shape | None:
    """Volume et tenons lus dans la bibliothèque."""
    import numpy as np

    from brick_factory.geometry.voxels import solid_grid
    from brick_factory.sources.ldraw_geometry import Instance

    instances: list[Instance] = []
    try:
        triangles = library.triangles(f"{ldraw_id}.dat", stud_names(library), instances)
    except LDrawFileNotFoundError:
        return None
    if len(triangles) == 0:
        return None
    upright = _upright(triangles)
    lower = np.floor(upright.min(axis=(0, 1)) / CELL) * CELL
    size = np.ceil((upright.max(axis=(0, 1)) - lower) / CELL).astype(int)
    if size.max() * CELL > _MAX_SIDE:
        return None
    grid = (int(size[0]), int(size[1]), int(size[2]))
    corner = (float(lower[0]), float(lower[1]), float(lower[2]))
    solid = solid_grid(upright, corner, (CELL, CELL, CELL), grid)
    studs, directions = [], []
    for item in instances:
        axis = _upright(item.matrix[:3, :3] @ np.array([0.0, -1.0, 0.0]))
        length = float(np.linalg.norm(axis))
        if length > 0:
            # Certains tenons partent d'un creux (pentes inversées) : on part du bout.
            tip = _upright(item.matrix[:3, 3]) + axis * STUD_HEIGHT
            studs.append(tip - axis / length * STUD_HEIGHT)
            directions.append(axis / length)
    return _shape(solid, lower, np.array(studs, float), np.array(directions, float))


def _upright(points: np.ndarray) -> np.ndarray:
    import numpy as np

    result: np.ndarray = np.stack([points[..., 0], points[..., 2], -points[..., 1]], axis=-1)
    return result


# --- Pièces calculées ------------------------------------------------------------


def computed_shape(part: ResolvedPart, spec: PartSpec) -> Shape | None:
    """Forme d'une pièce du catalogue, sans bibliothèque.

    Le dessous est représenté plein, percé d'un logement par tenon possible (et d'un
    trou au centre des tubes) : c'est ce qui compte pour l'emboîtement.
    """
    import numpy as np

    nx, ny = spec.studs_x, spec.studs_y
    height = spec.plates * PLATE_LDU
    lower = np.array([-nx * STUD_LDU / 2, -ny * STUD_LDU / 2, 0.0])
    upper = np.array([nx * STUD_LDU / 2, ny * STUD_LDU / 2, height])
    if spec.family is Family.TECHNIC_AXLE:
        lower, upper = np.array([-6.0, -ny * 10.0, 0.0]), np.array([6.0, ny * 10.0, 12.0])
    elif spec.family is Family.TECHNIC_PIN:
        lower, upper = np.array([-8.0, -20.0, -2.0]), np.array([8.0, 20.0, 14.0])
    counts = np.round((upper - lower) / CELL).astype(int)
    axes = [lower[a] + (np.arange(counts[a]) + 0.5) * CELL for a in range(3)]
    x, y, z = np.meshgrid(*axes, indexing="ij")
    solid = _body(spec, x, y, z)

    columns = [
        ((i - (nx - 1) / 2) * STUD_LDU, (j - (ny - 1) / 2) * STUD_LDU, j)
        for i in range(nx)
        for j in range(ny)
    ]
    studs: list[tuple[float, float, float]] = []
    directions: list[tuple[float, float, float]] = []
    if spec.family not in (Family.TECHNIC_AXLE, Family.TECHNIC_PIN):
        sockets = [(cx, cy) for cx, cy, j in columns if _receives(spec, j)]
        if spec.family not in (Family.SLOPE_INVERTED, Family.ARCH):
            sockets += [
                ((i - nx / 2) * STUD_LDU, (j - ny / 2) * STUD_LDU)
                for i in range(1, nx)
                for j in range(1, ny)
            ]
        for cx, cy in sockets:
            solid &= ~((np.hypot(x - cx, y - cy) < STUD_RADIUS) & (z < STUD_HEIGHT))
        if spec.studs:
            studs = [(cx, cy, height) for cx, cy, j in columns if _carries(spec, j)]
            directions = [(0.0, 0.0, 1.0)] * len(studs)
        if spec.family is Family.SNOT_BRICK:
            studs.append((0.0, -ny * STUD_LDU / 2, 14.0))
            directions.append((0.0, -1.0, 0.0))

    found = _shape(solid, lower, np.array(studs, float), np.array(directions, float), _mass(spec))
    return None if found is None else _in_ldraw_frame(found, part)


def _carries(spec: PartSpec, row: int) -> bool:
    """La rangée ``row`` (0 = avant) porte des tenons."""
    return spec.family is not Family.SLOPE or row >= spec.slope_rows


def _receives(spec: PartSpec, row: int) -> bool:
    """La rangée ``row`` se pose sur des tenons."""
    if spec.family is Family.SLOPE_INVERTED:
        return row >= spec.slope_rows
    if spec.family is Family.ARCH:
        return row in (0, spec.studs_y - 1)
    return True


def _body(spec: PartSpec, x: np.ndarray, y: np.ndarray, z: np.ndarray) -> np.ndarray:
    """Cellules de la pièce, dessous plein."""
    import numpy as np

    front = -spec.studs_y * STUD_LDU / 2
    height = spec.plates * PLATE_LDU
    full: np.ndarray = np.ones(x.shape, dtype=bool)
    family = spec.family
    if family in (Family.ROUND_BRICK, Family.ROUND_PLATE, Family.ROUND_TILE):
        full = np.hypot(x, y) < spec.studs_x * STUD_LDU / 2
        if family is Family.ROUND_BRICK and spec.studs_x == 2:  # trou en croix pour un axe
            wide = np.maximum(np.abs(x), np.abs(y)) < STUD_RADIUS
            full &= ~(wide & (np.minimum(np.abs(x), np.abs(y)) < 2))
    elif family is Family.SLOPE:
        lip = 4.0
        full = z < lip + (y - front) / (spec.slope_rows * STUD_LDU) * (height - lip)
    elif family is Family.SLOPE_INVERTED:
        lip = height - 4.0
        full = z > lip * (1 - (y - front) / (spec.slope_rows * STUD_LDU))
    elif family is Family.CURVED_SLOPE:
        run, drop = spec.studs_y * STUD_LDU, height - 4.0
        radius = (run**2 + drop**2) / (2 * drop)
        full = z < height - radius + np.sqrt(radius**2 - (front + run - y) ** 2)
    elif family is Family.ARCH:
        half = (spec.studs_y - 2) * STUD_LDU / 2
        rise = height - (8.0 if spec.plates == 3 else 12.0)
        full = (y / half) ** 2 + (z / rise) ** 2 > 1
    elif family is Family.TECHNIC_BRICK:
        for hole in range(1, spec.studs_y):
            radius = np.hypot(y - (hole - spec.studs_y / 2) * STUD_LDU, z - 14.0)
            full &= radius > np.where(np.abs(x) > 8, 8.0, STUD_RADIUS)
    elif family is Family.TECHNIC_AXLE:
        full = (np.abs(x) < 2) | (np.abs(z - 6) < 2)
    elif family is Family.TECHNIC_PIN:
        full = np.hypot(x, z - 6) < np.where(np.abs(y) < 2, 8.0, STUD_RADIUS)
    return full


def _mass(spec: PartSpec) -> float:
    """Masse d'une pièce creuse : dessus, parois, tubes et tenons aux cotes nominales."""
    import math

    n = NOMINAL
    nx, ny, height = spec.studs_x, spec.studs_y, n.height(spec.plates)
    if spec.family in (Family.TECHNIC_AXLE, Family.TECHNIC_PIN):
        return ny * n.pitch * 14.0 * ABS_DENSITY
    width, length = n.outer_size(nx, ny)
    inner = (width - 2 * n.wall_thickness) * (length - 2 * n.wall_thickness)
    volume = width * length * height - inner * (height - n.top_thickness)
    ring = math.pi / 4 * (n.tube_outer_diameter**2 - n.tube_inner_diameter**2)
    pin = math.pi / 4 * n.pin_diameter**2
    under = (nx - 1) * (ny - 1) * ring if min(nx, ny) > 1 else (max(nx, ny) - 1) * pin
    volume += under * (height - n.top_thickness)
    if spec.studs:
        rows = ny - (spec.slope_rows if spec.family is Family.SLOPE else 0)
        volume += nx * rows * math.pi / 4 * n.stud_diameter**2 * n.stud_height
    if spec.family in (Family.SLOPE, Family.SLOPE_INVERTED):
        volume *= 1 - spec.slope_rows / ny / 3
    return volume * ABS_DENSITY


@lru_cache(maxsize=256)
def part_mass(ldraw_id: str) -> float | None:
    """Grammes d'une pièce du catalogue, ou ``None`` si elle n'y est pas."""
    spec = next((s for s in catalog() if s.ldraw_id == ldraw_id), None)
    return None if spec is None else _mass(spec)


def _in_ldraw_frame(shape: Shape, part: ResolvedPart) -> Shape:
    """Passe du repère du catalogue (centre du dessous) à celui de la pièce LDraw."""
    import numpy as np

    align = part.alignment
    matrix = frame(grid_transform(part, 0, 0, 0))
    inverse = np.linalg.inv(matrix)
    offset = np.array([align.studs_x * STUD_LDU / 2, align.studs_y * STUD_LDU / 2, 0.0])
    turn = np.rint(inverse[:3, :3]).astype(int)
    shift = turn @ offset + inverse[:3, 3]

    def move(points: np.ndarray) -> np.ndarray:
        result: np.ndarray = points @ turn.T + shift
        return result

    # Les quarts de tour échangent les axes de la grille et en retournent.
    source = [int(np.flatnonzero(turn[a])[0]) for a in range(3)]
    solid = np.transpose(shape.solid, source)
    for axis in range(3):
        if turn[axis, source[axis]] < 0:
            solid = np.flip(solid, axis)
    top = shape.origin + np.array(shape.solid.shape) * CELL
    corners = np.sort(np.stack([move(shape.origin), move(top)]), axis=0)
    box = np.sort(np.stack([move(shape.lower), move(shape.upper)]), axis=0)
    return Shape(
        solid=np.ascontiguousarray(solid),
        origin=corners[0],
        studs=move(shape.studs),
        directions=shape.directions @ turn.T,
        mass=shape.mass,
        center=move(shape.center),
        lower=box[0],
        upper=box[1],
        computed=True,
    )


def frame(transform: tuple[float, ...]) -> np.ndarray:
    """Matrice 4 × 4 d'un placement LDraw, dans le repère redressé (Z vers le haut)."""
    import numpy as np

    flip = np.array([[1.0, 0, 0], [0, 0, 1], [0, -1, 0]])  # (x, y, z) → (x, z, −y)
    result = np.eye(4)
    result[:3, :3] = flip @ np.array(transform[3:], dtype=float).reshape(3, 3) @ flip.T
    result[:3, 3] = flip @ np.array(transform[:3], dtype=float)
    return result
