"""Sets géants : une forme de plusieurs mètres, creuse, coupée en sections à monter une à une.

À cette taille, une seule grille de plaques ne tient plus en mémoire, et un modèle de 100 000
pièces ne s'ouvre nulle part. La forme est donc mesurée en briques entières (8 × 8 × 9,6 mm),
vidée, puis coupée en sections d'environ 50 cm de large et 11,5 cm de haut. Comme dans un mur,
les sections d'un étage chevauchent celles de l'étage du dessous. Chacune devient, à la demande,
un modèle ordinaire, avec sa notice et ses plateaux.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from brick_factory.engine.form import (
    ANY,
    FINE,
    Form,
    _bodies,
    _fill,
    _nearest,
    _reduce,
    _rgb,
    _surface,
    lab,
)
from brick_factory.engine.generate import ABS_COLORS, Options, bricks_of, solve
from brick_factory.engine.layout import BAND
from brick_factory.engine.sketch import Volume
from brick_factory.errors import BrickFactoryError
from brick_factory.parts.colors import Color, resolve_color
from brick_factory.parts.nominal import NOMINAL

if TYPE_CHECKING:
    import numpy as np
    import trimesh

    from brick_factory.project.model import Brick

#: Cellule : un tenon de côté, une brique de haut (mm).
CELL = (NOMINAL.pitch, NOMINAL.pitch, NOMINAL.plate_height * BAND)
MIN_HEIGHT_M, MAX_HEIGHT_M = 0.5, 10.0
#: Cellules de la boîte qui entoure la forme : au-delà, trop de mémoire pour le Mac.
MAX_CELLS = 220_000_000
#: Étage : 12 briques de haut. Section : 64 tenons de côté au plus.
STOREY = 12
SECTION = 64
#: Un morceau plus petit rejoint la section voisine.
_CRUMB = 48
#: Une section qui n'est posée sur rien doit pendre à assez de tenons : un pour 80 cellules (25 g,
#: le quart de ce qu'un tenon retient).
_FEW = 8
_HUNG_CELLS = 80
_SLAB = 48
#: Relevé sur des sections générées (parois de 2 à 6 tenons) : masse d'une cellule remplie,
#: et cellules par pièce.
CELL_G = 0.317
CELLS_PER_PIECE = 5.3


@dataclass
class Body:
    """Forme creuse, en cellules. Tableaux rangés par cellule pleine."""

    size: tuple[int, int, int]
    """Encombrement : largeur, profondeur, hauteur, en cellules."""
    cells: np.ndarray
    """n × 3 : position de chaque cellule à construire."""
    tint: np.ndarray
    """Rang dans ``colors``, ou ``ANY`` si la cellule ne se voit pas."""
    section: np.ndarray
    """Numéro de section, à partir de 0."""
    colors: list[Color]
    wall: int
    frontage: tuple[np.ndarray, np.ndarray]
    """Largeur vue de côté (le long de y, puis de x) à chaque niveau, en tenons."""
    mast: Mast | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def size_m(self) -> tuple[float, float, float]:
        x, y, z = (round(n * c / 1000, 2) for n, c in zip(self.size, CELL, strict=True))
        return x, y, z

    @property
    def sections(self) -> int:
        return int(self.section.max()) + 1

    @property
    def weight_kg(self) -> float:
        return len(self.cells) * CELL_G / 1000

    @property
    def pieces(self) -> int:
        """Estimation, à trois chiffres : le compte exact vient avec chaque section en briques."""
        return int(float(f"{len(self.cells) / CELLS_PER_PIECE:.3g}"))


@dataclass
class Mast:
    """Place trouvée pour l'armature, à l'intérieur de la forme."""

    x: int
    y: int
    top: int
    """Niveau atteint par le mât."""
    room_mm: float
    """Rayon libre pour le mât."""
    arms: list[Arm] = field(default_factory=list)


@dataclass(frozen=True)
class Arm:
    """Bras horizontal, du mât jusqu'à la paroi qu'il porte."""

    level: int
    angle: float
    """En degrés, dans le sens direct."""
    length_mm: float
    cell: tuple[int, int, int]
    """Cellule de paroi touchée."""
    rods: tuple[tuple[int, int, int], ...] = ()
    """Cellules de paroi portées par une tige verticale fixée au bras : planchers et voûtes
    presque plats, que rien ne tient de côté."""


# --- Arbre ---------------------------------------------------------------------------------


def tree(
    height: float = 6.0,
    spread: float = 0.55,
    trunk: str = "marron",
    leaves: str = "vert",
    accent: str | None = "vert clair",
) -> list[Volume]:
    """Arbre : tronc qui s'évase au sol, branches, feuillage en boules. En mètres.

    ``spread`` : largeur du feuillage par rapport à la hauteur. Les boules se recouvrent : le
    creux du feuillage est d'un seul tenant, et les bras de l'armature y passent.
    """
    wide = height * spread
    foot, bole = 0.14 * height, 0.1 * height
    crown = 0.36 * height  # bas du feuillage
    tall = height - crown
    parts = [
        Volume(shape="cylinder", size=(foot, foot, 0.1 * height), top=bole / foot, color=trunk),
        Volume(shape="cylinder", size=(bole, bole, 0.6 * height), top=0.8, color=trunk),
        Volume(
            shape="ellipsoid",
            size=(0.72 * wide, 0.72 * wide, 0.9 * tall),
            at=(0, 0, height - 0.9 * tall),
            color=leaves,
        ),
    ]
    for ring, (count, level, ball, away) in enumerate(((6, 0.0, 0.46, 0.27), (4, 0.36, 0.42, 0.2))):
        for n in range(count):
            angle = 2 * math.pi * (n + ring / 2) / count
            size = ball * wide
            at = (
                away * wide * math.cos(angle),
                away * wide * math.sin(angle),
                crown + (level + 0.05 * (n % 2)) * tall,
            )
            shade = accent if accent and (n + ring) % 3 == 0 else leaves
            parts.append(
                Volume(shape="ellipsoid", size=(size, size, 0.95 * size), at=at, color=shade)
            )
    return parts


# --- De la forme aux cellules ----------------------------------------------------------------


def build_body(
    meshes: Sequence[trimesh.Trimesh],
    height_m: float,
    *,
    wall: int = 2,
    frame: bool = True,
    color: str | None = None,
    max_colors: int = 6,
    arm_every_m: float = 0.5,
    arms_around: int = 8,
) -> Body:
    """Met la forme (Z vers le haut) à ``height_m`` mètres, la vide et la coupe en sections."""
    import numpy as np

    if not MIN_HEIGHT_M <= height_m <= MAX_HEIGHT_M:
        raise BrickFactoryError(
            f"hauteur {height_m:g} m : choisir entre {MIN_HEIGHT_M:g} et {MAX_HEIGHT_M:g} m"
        )
    corners = np.array([m.bounds for m in meshes])
    low, high = corners[:, 0].min(axis=0), corners[:, 1].max(axis=0)
    extent = high - low
    if not np.isfinite(extent).all() or extent.min() <= 0:
        raise BrickFactoryError("forme vide ou plate")
    scale = height_m * 1000 / float(extent[2])
    cell = np.array(CELL)
    size = np.maximum(np.ceil(extent * scale / cell - 1e-6), 1).astype(int)
    size[2] = max(1, round(height_m * 1000 / CELL[2]))
    if int(np.prod(size)) > MAX_CELLS:
        wide = max(extent[0], extent[1]) * scale / 1000
        raise BrickFactoryError(
            f"trop grand à calculer : {wide:.1f} m de large pour {height_m:g} m de haut ; "
            "réduire la hauteur, ou choisir une forme plus élancée"
        )
    offset = (size * cell - extent * scale) / 2 - low * scale
    offset[2] = -low[2] * scale
    solid = _solid(meshes, scale, offset, cell, (int(size[0]), int(size[1]), int(size[2])))
    solid, dropped = _one_piece(solid)
    if not solid.any():
        raise BrickFactoryError("forme trop fine à cette taille : augmenter la hauteur")
    rise = max(2, math.ceil(wall * CELL[0] / CELL[2]))
    inside = _eroded(solid, wall, rise)
    mast = find_mast(solid, inside, rise, arm_every_m, arms_around) if frame else None
    shell = solid & ~inside
    if mast is not None:
        shell &= ~_around(mast, (int(size[0]), int(size[1]), int(size[2])))
    cells = np.argwhere(shell).astype(np.int32)
    body = Body(
        size=(int(size[0]), int(size[1]), int(size[2])),
        cells=cells,
        tint=np.full(len(cells), ANY, dtype=np.int16),
        section=_sections(cells, shell.shape),
        colors=[],
        wall=wall,
        frontage=(solid.any(axis=0).sum(axis=0), solid.any(axis=1).sum(axis=0)),
        mast=mast,
    )
    if dropped > 0.001 * solid.sum():
        body.warnings.append("des morceaux détachés du reste de la forme ne sont pas construits")
    _paint(body, solid, meshes, scale, offset, color, max_colors)
    return body


def _solid(
    meshes: Sequence[Any],
    scale: float,
    offset: np.ndarray,
    cell: np.ndarray,
    shape: tuple[int, int, int],
) -> np.ndarray:
    """Cellules pleines, calculées tranche par tranche pour épargner la mémoire."""
    import numpy as np

    solid = np.zeros(shape, dtype=bool)
    bodies = [body * scale + offset for mesh in meshes for body in _bodies(mesh)]
    for low in range(0, shape[2], _SLAB):
        high = min(low + _SLAB, shape[2])
        bottom, top = low * cell[2], high * cell[2]
        for body in bodies:
            heights = body[:, :, 2]
            if heights.max() <= bottom or heights.min() >= top:
                continue
            part = _fill(body - np.array([0, 0, bottom]), cell, (shape[0], shape[1], high - low))
            solid[:, :, low:high] |= part
    return solid


def _one_piece(solid: np.ndarray) -> tuple[np.ndarray, int]:
    """Plus grand morceau ; renvoie aussi le nombre de cellules écartées."""
    import numpy as np
    from scipy.ndimage import label

    parts, count = label(solid, output=np.int32)
    if count <= 1:
        return solid, 0
    sizes = np.bincount(parts.ravel())
    sizes[0] = 0
    kept: np.ndarray = parts == int(sizes.argmax())
    return kept, int(sizes.sum() - sizes.max())


def _eroded(solid: np.ndarray, across: int, up: int) -> np.ndarray:
    """Intérieur : ce qui est à plus de ``across`` tenons et ``up`` briques de la surface."""
    import numpy as np
    from scipy.ndimage import minimum_filter1d

    kept = solid.astype(np.uint8)
    for axis, reach in ((0, across), (1, across), (2, up)):
        kept = minimum_filter1d(kept, 2 * reach + 1, axis=axis, mode="constant", cval=0)
    result: np.ndarray = kept.astype(bool)
    return result


def _sections(cells: np.ndarray, shape: tuple[int, ...]) -> np.ndarray:
    """Coupe en étages, puis en carrés décalés d'un étage à l'autre, d'un seul morceau chacun."""
    import numpy as np
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    storey = cells[:, 2] // STOREY
    shift = (storey % 2) * (SECTION // 2)
    square = np.stack([(cells[:, 0] + shift) // SECTION, (cells[:, 1] + shift) // SECTION], axis=1)
    pairs = [neighbours(cells, shape, axis) for axis in range(3)]
    near = np.concatenate([p[storey[p[:, 0]] == storey[p[:, 1]]] for p in pairs])
    same = (square[near[:, 0]] == square[near[:, 1]]).all(axis=1)
    inner, outer = near[same], near[~same]
    count = len(cells)
    graph = coo_matrix((np.ones(len(inner), np.int8), (inner[:, 0], inner[:, 1])), (count, count))
    owner = connected_components(graph, directed=False)[1]
    # Les miettes rejoignent la voisine qu'elles touchent le plus.
    for _ in range(3):
        sizes = np.bincount(owner)
        small = sizes < _CRUMB
        a, b = owner[outer[:, 0]], owner[outer[:, 1]]
        edges = np.concatenate([np.stack([a, b], 1), np.stack([b, a], 1)])
        edges = edges[(edges[:, 0] != edges[:, 1]) & small[edges[:, 0]]]
        if not len(edges):
            break
        found, times = np.unique(edges, axis=0, return_counts=True)
        order = np.lexsort((times, sizes[found[:, 1]] >= _CRUMB, found[:, 0]))
        found = found[order]
        last = np.append(found[1:, 0] != found[:-1, 0], True)
        target = np.arange(len(sizes))
        # Une miette ne rejoint qu'une section plus grosse : pas de tour en rond.
        for crumb, other in found[last].tolist():
            if (sizes[other], other) > (sizes[crumb], crumb):
                target[crumb] = target[other]
        owner = np.unique(target[owner], return_inverse=True)[1].reshape(-1)
    owner = _anchored(owner, pairs, cells[:, 2] == 0)
    # Numéros dans l'ordre du montage : par étage, puis de l'avant vers le fond.
    first = np.full(int(owner.max()) + 1, 0.0)
    total = np.bincount(owner)
    middle = [np.bincount(owner, cells[:, axis]) / total for axis in range(2)]
    first[owner] = storey
    order = np.lexsort((middle[0], middle[1], first))
    rank = np.empty(len(order), dtype=np.int32)
    rank[order] = np.arange(len(order))
    result: np.ndarray = rank[owner]
    return result


def _anchored(owner: np.ndarray, pairs: list[np.ndarray], ground: np.ndarray) -> np.ndarray:
    """Réunit à sa voisine une section qu'aucun tenon ne relie au reste, même de proche en proche.

    Sous un plafond presque plat, une section peut n'avoir rien dessus ni dessous : sans cela,
    elle tomberait.
    """
    import numpy as np
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    for _ in range(20):
        count = int(owner.max()) + 1
        a, b = owner[pairs[2][:, 0]], owner[pairs[2][:, 1]]
        graph = coo_matrix((np.ones(len(a), np.int8), (a, b)), (count, count))
        groups, group = connected_components(graph, directed=False)
        held = np.zeros(groups, dtype=bool)
        held[group[owner[ground]]] = True
        # Pendue à trop peu de tenons : aussi fragile que détachée.
        under = np.bincount(b, minlength=count) + np.bincount(owner[ground], minlength=count)
        above = np.bincount(a, minlength=count) - np.bincount(a[a == b], minlength=count)
        under -= np.bincount(b[a == b], minlength=count)
        weak = (under < _FEW) & (above * _HUNG_CELLS < np.bincount(owner))
        if weak.any():
            group, groups = np.where(weak, groups + np.arange(count), group), groups + count
            held = np.append(held, np.zeros(count, dtype=bool))
            held[groups - count + np.flatnonzero(~weak)] = True
        if held[group].all():
            break
        side = owner[np.concatenate(pairs[:2])]
        side = np.concatenate([side, side[:, ::-1]])
        side = side[~held[group[side[:, 0]]] & held[group[side[:, 1]]]]
        if not len(side):
            break
        found, times = np.unique(side, axis=0, return_counts=True)
        target = np.arange(count)
        done: set[int] = set()
        for n in np.argsort(-times).tolist():
            loose, firm = int(found[n, 0]), int(found[n, 1])
            if int(group[loose]) not in done:
                done.add(int(group[loose]))
                target[loose] = firm
        owner = np.unique(target[owner], return_inverse=True)[1].reshape(-1)
    return owner


def neighbours(cells: np.ndarray, shape: tuple[int, ...], axis: int) -> np.ndarray:
    """Paires de cellules pleines voisines le long d'un axe (rangs, la plus basse d'abord)."""
    import numpy as np

    # ``cells`` est dans l'ordre d'argwhere : la position à plat est croissante.
    steps = ((shape[1] + 1) * (shape[2] + 1), shape[2] + 1, 1)
    flat = cells.astype(np.int64) @ np.array(steps, dtype=np.int64)
    wanted = flat + steps[axis]
    found = np.minimum(np.searchsorted(flat, wanted), len(flat) - 1)
    hit = flat[found] == wanted
    return np.stack([np.flatnonzero(hit), found[hit]], axis=1)


def _paint(
    body: Body,
    solid: np.ndarray,
    meshes: Sequence[Any],
    scale: float,
    offset: np.ndarray,
    color: str | None,
    max_colors: int,
) -> None:
    """Couleur des cellules visibles : celle du point de la surface le plus proche."""
    import numpy as np
    from scipy.spatial import cKDTree

    seen = np.zeros(len(body.cells), dtype=bool)
    around = np.pad(solid, 1)
    for axis in range(3):
        for way in (-1, 1):
            at = body.cells + 1
            at[:, axis] += way
            # Le dessous du modèle, contre le sol, ne se voit pas.
            hidden = around[tuple(at.T)] | (at[:, 2] == 0)
            seen |= ~hidden
    if color is not None:
        body.colors = [resolve_color(color)]
        body.tint[seen] = 0
        return
    shades = [resolve_color(c) for c in ABS_COLORS]
    target = lab(np.array([_rgb(c.value) for c in shades], dtype=float))
    area = sum(float(m.area) for m in meshes) or 1.0
    spots, choices = [], []
    for number, mesh in enumerate(meshes):
        amount = max(200, int(1_500_000 * float(mesh.area) / area))
        points, _, rgb = _surface(mesh, amount, seed=number)
        spots.append(points * scale + offset)
        choices.append(_nearest(lab(rgb), target))
    places = (body.cells[seen] + 0.5) * np.array(CELL)
    nearest = cKDTree(np.concatenate(spots)).query(places, workers=-1)[1]
    choice = np.concatenate(choices)[nearest]
    kept = _reduce(np.eye(len(shades))[choice], target, max_colors)
    distance = np.linalg.norm(target[:, None] - target[kept][None], axis=2)
    body.tint[seen] = distance.argmin(axis=1)[choice]
    body.colors = [shades[k] for k in kept]


# --- Place de l'armature ---------------------------------------------------------------------

#: Écart entre deux tiges verticales le long d'un bras.
ROD_EVERY_MM = 250.0
#: Tige la plus longue.
MAX_ROD_MM = 600.0
#: Rayon gardé libre autour du mât, mm : le plus gros tube du catalogue, et de quoi le glisser.
_ROOM_MM = (120.0, 90.0, 65.0, 45.0)


def find_mast(
    solid: np.ndarray, inside: np.ndarray, roof: int, every_m: float, around: int
) -> Mast | None:
    """Axe vertical le plus haut qui reste à l'intérieur depuis le sol, et ses bras.

    ``roof`` : niveaux de briques laissés au-dessus du mât.
    """
    import numpy as np
    from scipy.ndimage import distance_transform_edt

    size = solid.shape
    found: list[Mast] = []
    gaps = [
        distance_transform_edt(np.pad(solid[:, :, level], 1))[1:-1, 1:-1].astype(np.float32)
        for level in range(size[2])
    ]
    for room in _ROOM_MM:
        reach = room / CELL[0] + 1  # et un tenon de matière devant
        free = np.ones(size[:2], dtype=bool)
        height = np.zeros(size[:2], dtype=np.int32)
        center = np.zeros(size[:2])
        for gap in gaps:
            free &= gap > reach
            if not free.any():
                break
            height[free] += 1
            center[free] += gap[free]
        top = int(height.max())
        best = np.where(height >= top - 2, center, -1.0)
        x, y = (int(v) for v in np.unravel_index(int(best.argmax()), best.shape))
        found.append(Mast(x, y, int(height[x, y]) - roof, room))
    highest = max(mast.top for mast in found)
    if highest < 0.35 * size[2]:
        return None
    # Le plus large des passages qui montent presque aussi haut que le meilleur.
    mast = next(m for m in found if m.top >= 0.95 * highest)
    mast.arms = _arms(mast, solid, inside, every_m, around)
    return mast


def _around(mast: Mast, size: tuple[int, int, int]) -> np.ndarray:
    """Passage du mât, à laisser vide."""
    import numpy as np

    x, y = np.ogrid[: size[0], : size[1]]
    hole = np.hypot(x - mast.x, y - mast.y) * CELL[0] <= mast.room_mm
    result = np.zeros(size, dtype=bool)
    result[:, :, : mast.top] = hole[:, :, None]
    return result


def _arms(
    mast: Mast, solid: np.ndarray, inside: np.ndarray, every_m: float, around: int
) -> list[Arm]:
    import numpy as np

    step = max(3, round(every_m * 1000 / CELL[2]))
    arms = []
    hub = mast.room_mm / CELL[0]
    for rank, level in enumerate(range(step // 2, mast.top, step)):
        for n in range(around):
            angle = 360 * (n + (rank % 2) / 2) / around
            way = np.array([math.cos(math.radians(angle)), math.sin(math.radians(angle))])
            distance = hub
            while True:
                x, y = (round(c + distance * w) for c, w in zip((mast.x, mast.y), way, strict=True))
                if not (0 <= x < solid.shape[0] and 0 <= y < solid.shape[1]):
                    break
                if not inside[x, y, level]:
                    if solid[x, y, level]:
                        length = distance * CELL[0]
                        rods = _rods(mast, way, distance, level, step, solid, inside)
                        arms.append(Arm(level, angle, length, (x, y, level), rods))
                    break
                distance += 0.5
    return arms


def _rods(
    mast: Mast,
    way: np.ndarray,
    distance: float,
    level: int,
    reach: int,
    solid: np.ndarray,
    inside: np.ndarray,
) -> tuple[tuple[int, int, int], ...]:
    """Parois au-dessus et au-dessous du bras, à moins d'un écart entre deux bras."""
    found = []
    step = ROD_EVERY_MM / CELL[0]
    along = mast.room_mm / CELL[0] + step
    while along < distance - step / 2:
        x, y = (round(c + along * w) for c, w in zip((mast.x, mast.y), way, strict=True))
        for turn in (-1, 1):
            for gap in range(1, reach + 1):
                z = level + turn * gap
                if not 0 <= z < solid.shape[2]:
                    break
                if not inside[x, y, z]:
                    if solid[x, y, z]:
                        found.append((x, y, z))
                    break
        along += step
    return tuple(found)


def reach(body: Body, spots: np.ndarray) -> int:
    """Ajoute un bras au-dessus (ou au-dessous) de chaque cellule donnée, avec sa tige.

    Renvoie le nombre de points qu'un bras a pu atteindre.
    """
    import numpy as np

    mast = body.mast
    if mast is None:
        return 0
    shell = np.zeros(body.size, dtype=bool)
    shell[tuple(body.cells.T)] = True
    done = 0
    limit = round(MAX_ROD_MM / CELL[2])
    for x, y, z in spots.tolist():
        away = np.array([x - mast.x, y - mast.y], dtype=float)
        distance = float(np.hypot(*away))
        if distance * CELL[0] <= mast.room_mm:
            continue
        steps = np.arange(mast.room_mm / CELL[0], distance, 0.5)[:, None]
        line = np.rint(np.array([mast.x, mast.y]) + steps * away / distance).astype(int)
        # Face intérieure de la paroi, au-dessus puis au-dessous de la cellule.
        for turn in (1, -1):
            face = z
            while 0 <= face + turn < mast.top and shell[x, y, face + turn]:
                face += turn
            level = next(
                (
                    height
                    for height in range(face + turn, face + turn * (limit + 1), turn)
                    if 0 <= height < mast.top
                    and not shell[line[:, 0], line[:, 1], height].any()
                    and not shell[
                        x, y, min(face + turn, height) : max(face + turn, height) + 1
                    ].any()
                ),
                None,
            )
            if level is not None:
                angle = math.degrees(math.atan2(away[1], away[0])) % 360
                at = (x, y, face)
                mast.arms.append(Arm(level, angle, distance * CELL[0], at, (at,)))
                done += 1
                break
    return done


# --- Une section en briques ------------------------------------------------------------------


def section_bricks(body: Body, number: int) -> tuple[list[Brick], list[str]]:
    """Briques de la section ``number`` (à partir de 1), posée à l'origine, et les remarques."""
    import numpy as np

    if not 1 <= number <= body.sections:
        raise BrickFactoryError(f"section {number} inconnue (de 1 à {body.sections})")
    mine = body.section == number - 1
    cells, tint = body.cells[mine], body.tint[mine]
    low = cells.min(axis=0)
    at = cells - low
    shape = at.max(axis=0) + 1
    full = np.zeros(shape, dtype=bool)
    full[tuple(at.T)] = True
    shades = np.full(shape, ANY, dtype=np.int16)
    shades[tuple(at.T)] = tint
    full, shades = np.repeat(full, BAND, axis=2), np.repeat(shades, BAND, axis=2)
    fine = full
    for axis, times in enumerate(FINE):
        fine = np.repeat(fine, times, axis=axis)
    # Une plaque de renfort ne doit pas prendre la place d'une section voisine.
    others = body.cells[~mine] - low
    others = others[((others >= 0) & (others < shape)).all(axis=1)]
    taken = np.zeros(full.shape, dtype=bool)
    for plate in range(BAND):
        taken[others[:, 0], others[:, 1], others[:, 2] * BAND + plate] = True
    form = Form(full, shades, fine, body.colors, clear=taken)
    options = Options(slopes=False, hollow=False, saving=True, tries=2)
    _, layout, notes = solve(form, full.copy(), options)
    return bricks_of(layout, body.colors), notes
