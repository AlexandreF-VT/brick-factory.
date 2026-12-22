"""Assemblage d'un modèle : qui s'emboîte dans qui, ce qui se chevauche, ce qui flotte.

Les liaisons sont trouvées par la géométrie : un tenon tient dans une pièce si la
place est libre et si la matière l'entoure (paroi, tube, trou Technic…). Cela marche
pour toute pièce, dans toute orientation. Les autres liaisons (pin, axe, clip, main
de minifig) sont reconnues quand une pièce est prise dans une autre.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import cached_property
from typing import TYPE_CHECKING, Any

from brick_factory.checks.shapes import CELL, STUD_RADIUS, Shape, frame, shape_of
from brick_factory.parts.placement import grid_transform, resolve_part
from brick_factory.project.model import BrickModel
from brick_factory.sources.ldraw_geometry import LDrawLibrary, OverlayLibrary

if TYPE_CHECKING:
    import numpy as np

#: Volume commun (en cellules de 0,5 mm³) à partir duquel deux pièces se chevauchent.
MIN_OVERLAP_CELLS = 16
#: Case de la recherche de voisins, en LDU.
_BUCKET = 40.0
#: Une pièce à moins de cette hauteur du point le plus bas est posée sur la table.
_GROUND = 1.5
#: Écart de hauteur d'une pièce posée sur une autre sans s'emboîter (tenons : 4 LDU).
_REST_GAP = 6.0
#: Part commune (de la plus petite) au-delà de laquelle un recouvrement est certain.
_CERTAIN_SHARE = 0.3


@dataclass(frozen=True, eq=False)
class Piece:
    """Pièce posée. ``index`` : numéro dans la liste des briques, à partir de 0."""

    index: int
    key: str
    shape: Shape
    matrix: np.ndarray
    lower: np.ndarray
    upper: np.ndarray

    @cached_property
    def studs(self) -> np.ndarray:
        result: np.ndarray = self.shape.studs @ self.matrix[:3, :3].T + self.matrix[:3, 3]
        return result

    @cached_property
    def directions(self) -> np.ndarray:
        result: np.ndarray = self.shape.directions @ self.matrix[:3, :3].T
        return result

    @cached_property
    def inverse(self) -> np.ndarray:
        import numpy as np

        result: np.ndarray = np.linalg.inv(self.matrix)
        return result

    @cached_property
    def center(self) -> np.ndarray:
        result: np.ndarray = self.matrix[:3, :3] @ self.shape.center + self.matrix[:3, 3]
        return result


@dataclass
class Link:
    """Liaison entre deux pièces (``a`` < ``b`` n'est pas garanti : ``a`` porte les tenons)."""

    a: int
    b: int
    points: list[tuple[float, float, float]] = field(default_factory=list)
    """Base des tenons de ``a`` pris dans ``b`` (vide : pin, axe, clip…)."""
    direction: tuple[float, float, float] = (0.0, 0.0, 1.0)

    @property
    def studs(self) -> int:
        return len(self.points)


@dataclass
class Assembly:
    pieces: dict[int, Piece]
    links: list[Link]
    collisions: list[tuple[int, int]]
    """Chevauchements certains."""
    doubtful: list[tuple[int, int]]
    """Petits recouvrements de pièces mesurées dans LDraw : pneu serré sur sa jante,
    détail simplifié… Comptés comme des liaisons."""
    unmeasured: list[int]
    """Pièces sans géométrie, ou souples : ni collision ni liaison connue."""
    ground: set[int]
    """Pièces posées sur la table."""

    def groups(self) -> list[list[int]]:
        """Ensembles de pièces reliées, le plus grand d'abord."""
        parent = {i: i for i in self.pieces}

        def root(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        for link in self.links:
            parent[root(link.a)] = root(link.b)
        found: dict[int, list[int]] = defaultdict(list)
        for i in self.pieces:
            found[root(i)].append(i)
        return sorted(found.values(), key=lambda g: (-len(g), g[0]))

    def rests(self, group: list[int]) -> bool:
        """Le groupe est posé sur la table ou sur une pièce d'un autre groupe."""
        import numpy as np

        members = set(group)
        if members & self.ground:
            return True
        others = [p for i, p in self.pieces.items() if i not in members]
        for index in group:
            piece = self.pieces[index]
            for other in others:
                if (
                    abs(piece.lower[2] - other.upper[2]) > _REST_GAP
                    or (piece.lower[:2] + 1 >= other.upper[:2]).any()
                    or (other.lower[:2] + 1 >= piece.upper[:2]).any()
                ):
                    continue
                drop = np.eye(4)
                for depth in (CELL, _REST_GAP):
                    drop[2, 3] = -depth
                    relative = other.inverse @ drop @ piece.matrix
                    if _touch(piece.shape, other.shape, relative)[0] > 0:
                        return True
        return False


def assemble(model: BrickModel, library: LDrawLibrary | None = None) -> Assembly:
    """Mesure les pièces du modèle et cherche liaisons et chevauchements."""
    pieces, unmeasured = _pieces(model, library)
    finder = _Finder(pieces)
    links = finder.stud_links()
    linked = {frozenset((k.a, k.b)) for k in links}
    shared, fits = finder.contacts(linked)
    links += fits
    certain, doubtful = set(), set()
    for pair in [*shared, *finder.blocked]:
        a, b = (pieces[i].shape for i in pair)
        exact = a.computed and b.computed
        smallest = min(int(a.solid.sum()), int(b.solid.sum()))
        if exact or shared.get(pair, 0) > _CERTAIN_SHARE * smallest:
            certain.add(pair)
        else:
            doubtful.add(pair)
    doubtful -= certain
    links += [Link(a, b) for a, b in sorted(doubtful) if frozenset((a, b)) not in linked]
    floor = min((float(p.lower[2]) for p in pieces.values()), default=0.0)
    ground = {i for i, p in pieces.items() if p.lower[2] <= floor + _GROUND}
    return Assembly(pieces, links, sorted(certain), sorted(doubtful), unmeasured, ground)


def _pieces(model: BrickModel, library: LDrawLibrary | None) -> tuple[dict[int, Piece], list[int]]:
    if library is not None and model.embedded:
        library = OverlayLibrary(library, model.embedded)
    known: dict[str, tuple[Any, Shape | None]] = {}
    matrices: dict[Any, np.ndarray] = {}
    pieces: dict[int, Piece] = {}
    unmeasured: list[int] = []
    for index, brick in enumerate(model.bricks):
        if brick.ldraw_id not in known:
            known[brick.ldraw_id] = _measure(brick.ldraw_id, library)
        part, shape = known[brick.ldraw_id]
        if part is None or shape is None or brick.flexible:
            unmeasured.append(index)
            continue
        if brick.transform is not None:
            matrix = frame(brick.transform)
        else:
            base = matrices.get((brick.ldraw_id, brick.rot))
            if base is None:
                base = frame(grid_transform(part, 0, 0, 0, brick.rot))
                matrices[brick.ldraw_id, brick.rot] = base
            matrix = base.copy()
            matrix[:3, 3] += (brick.x * 20.0, brick.y * 20.0, brick.z * 8.0)
        lower, upper = _box(shape, matrix)
        pieces[index] = Piece(index, brick.ldraw_id, shape, matrix, lower, upper)
    return pieces, unmeasured


def _measure(ldraw_id: str, library: LDrawLibrary | None) -> tuple[Any, Shape | None]:
    from brick_factory.errors import BrickFactoryError

    try:
        part = resolve_part(ldraw_id, library)
    except BrickFactoryError:
        return None, None
    return part, shape_of(part, library)


def _box(shape: Shape, matrix: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Encombrement droit d'une pièce posée."""
    import numpy as np

    middle = (shape.lower + shape.upper) / 2
    half = (shape.upper - shape.lower) / 2
    center = matrix[:3, :3] @ middle + matrix[:3, 3]
    reach = np.abs(matrix[:3, :3]) @ half
    return center - reach, center + reach


def _stud_probe() -> tuple[np.ndarray, np.ndarray]:
    """Points de contrôle d'un tenon : l'intérieur, puis les contacts autour (16 angles)."""
    import numpy as np

    core = [(0.0, 0.0, h) for h in (1.0, 3.0)]
    turns = np.arange(16) * np.pi / 8
    core += [(4 * np.cos(t), 4 * np.sin(t), h) for t in turns[::2] for h in (1.0, 3.0)]
    ring = [
        [(r * np.cos(t), r * np.sin(t), 2.0) for r in (STUD_RADIUS + 0.7, STUD_RADIUS + 1.4)]
        for t in turns
    ]
    return np.array(core), np.array(ring)


class _Finder:
    def __init__(self, pieces: dict[int, Piece]) -> None:
        self.pieces = pieces
        self.blocked: list[tuple[int, int]] = []
        """Tenon qui bute dans la matière d'une autre pièce."""
        self._buckets: dict[tuple[int, int, int], list[int]] = defaultdict(list)
        for index, piece in pieces.items():
            for bucket in _cells(piece.lower - 1, piece.upper + 1):
                self._buckets[bucket].append(index)
        self._core, self._ring = _stud_probe()
        self._known: dict[Any, str] = {}
        self._touching: dict[Any, tuple[int, bool]] = {}

    # --- Tenons ----------------------------------------------------------------

    def stud_links(self) -> list[Link]:
        links: dict[tuple[int, int, tuple[float, ...]], Link] = {}
        for index, piece in self.pieces.items():
            for base, axis in zip(piece.studs, piece.directions, strict=True):
                probe = base + axis * 2
                bucket = _bucket(probe)
                for other in self._buckets.get(bucket, ()):
                    target = self.pieces[other]
                    if other == index or not (
                        (probe > target.lower - 1).all() and (probe < target.upper + 1).all()
                    ):
                        continue
                    state = self._stud_in(base, axis, target)
                    if state == "blocked":
                        self.blocked.append((min(index, other), max(index, other)))
                    elif state == "held":
                        way = tuple(round(float(v), 3) + 0.0 for v in axis)
                        link = links.setdefault(
                            (index, other, way),
                            Link(index, other, direction=(way[0], way[1], way[2])),
                        )
                        link.points.append((float(base[0]), float(base[1]), float(base[2])))
        return list(links.values())

    def _stud_in(self, base: np.ndarray, axis: np.ndarray, target: Piece) -> str:
        """``held``, ``blocked`` ou ``free`` : le tenon dans la pièce ``target``."""
        import numpy as np

        turn = target.inverse[:3, :3]
        local = turn @ base + target.inverse[:3, 3]
        way = turn @ axis
        key = (target.key, *np.round(local, 1).tolist(), *np.round(way, 2).tolist())
        if key not in self._known:
            basis = _basis(way)
            if target.shape.contains(local + self._core @ basis).mean() > 0.2:
                state = "blocked"
            else:
                around = target.shape.contains(local + self._ring @ basis).any(axis=1)
                state = "held" if _surrounds(around) else "free"
            self._known[key] = state
        return self._known[key]

    # --- Volumes ---------------------------------------------------------------

    def contacts(
        self, linked: set[frozenset[int]]
    ) -> tuple[dict[tuple[int, int], int], list[Link]]:
        """Chevauchements (cellules communes par paire) et liaisons sans tenon."""
        overlaps, fits = {}, []
        for a, b in self._neighbours():
            shared, gripped = self._touch(self.pieces[a], self.pieces[b])
            if shared >= MIN_OVERLAP_CELLS:
                overlaps[a, b] = shared
            elif gripped and frozenset((a, b)) not in linked:
                fits.append(Link(a, b))
        return overlaps, fits

    def _neighbours(self) -> Iterator[tuple[int, int]]:
        """Paires dont les encombrements s'interpénètrent."""
        seen: set[tuple[int, int]] = set()
        for members in self._buckets.values():
            for n, a in enumerate(members):
                first = self.pieces[a]
                for b in members[n + 1 :]:
                    second = self.pieces[b]
                    pair = (min(a, b), max(a, b))
                    if pair in seen or not (
                        (first.lower + 1 < second.upper).all()
                        and (second.lower + 1 < first.upper).all()
                    ):
                        continue
                    seen.add(pair)
                    yield pair

    def _touch(self, a: Piece, b: Piece) -> tuple[int, bool]:
        import numpy as np

        if a.shape.solid.size > b.shape.solid.size:
            a, b = b, a
        relative = b.inverse @ a.matrix
        key = (a.key, b.key, *np.round(relative[:3], 2).ravel().tolist())
        if key not in self._touching:
            self._touching[key] = _touch(a.shape, b.shape, relative)
        return self._touching[key]


def _touch(a: Shape, b: Shape, relative: np.ndarray) -> tuple[int, bool]:
    """Cellules communes, et prise : ``a`` touche ``b`` sur des côtés opposés."""
    import numpy as np

    cells = np.argwhere(a.solid)
    turn, shift = relative[:3, :3], relative[:3, 3]
    placed = (a.origin + (cells + 0.5) * CELL) @ turn.T + shift
    near = ((placed > b.lower - 3) & (placed < b.upper + 3)).all(axis=1)
    cells, placed = cells[near], placed[near]
    if len(cells) == 0:
        return 0, False
    inside = b.contains(placed)
    if not np.allclose(np.abs(turn).max(axis=1), 1, atol=1e-3):
        # Pièce inclinée : la grille arrondit, seules les cellules profondes comptent.
        inside &= _deep(a.solid, cells) | b.contains_deep(placed)
    shared = int(inside.sum())
    if shared >= MIN_OVERLAP_CELLS:
        return shared, False
    sides = 0
    for axis in range(3):
        step = turn[:, axis] * CELL
        both = [int(b.contains(placed + sign * step).sum()) >= 2 for sign in (-1, 1)]
        sides += all(both)
    return shared, sides >= 1


def _deep(solid: np.ndarray, cells: np.ndarray) -> np.ndarray:
    """Cellules entourées de matière sur leurs six faces."""
    import numpy as np

    padded = np.pad(solid, 1)
    c = cells + 1
    result = np.ones(len(cells), dtype=bool)
    for axis in range(3):
        for sign in (-1, 1):
            moved = c.copy()
            moved[:, axis] += sign
            result &= padded[moved[:, 0], moved[:, 1], moved[:, 2]]
    return result


def _surrounds(contacts: np.ndarray) -> bool:
    """Les contacts tiennent le tenon : pas de demi-tour entier sans matière."""
    import numpy as np

    hits = np.flatnonzero(contacts)
    if len(hits) < 2:
        return False
    gaps = np.diff(np.append(hits, hits[0] + len(contacts)))
    return bool(gaps.max() <= len(contacts) // 2 + 1)


def _basis(axis: np.ndarray) -> np.ndarray:
    """Repère (lignes) dont la troisième direction est ``axis``."""
    import numpy as np

    helper = np.array([1.0, 0, 0]) if abs(axis[0]) < 0.9 else np.array([0, 1.0, 0])
    side = np.cross(axis, helper)
    side /= np.linalg.norm(side)
    return np.array([np.cross(side, axis), side, axis])


def _bucket(point: np.ndarray) -> tuple[int, int, int]:
    x, y, z = (int(v // _BUCKET) for v in point)
    return x, y, z


def _cells(lower: np.ndarray, upper: np.ndarray) -> Iterator[tuple[int, int, int]]:
    low, high = _bucket(lower), _bucket(upper)
    for x in range(low[0], high[0] + 1):
        for y in range(low[1], high[1] + 1):
            for z in range(low[2], high[2] + 1):
                yield x, y, z
