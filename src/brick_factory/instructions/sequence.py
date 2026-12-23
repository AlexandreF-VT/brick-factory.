"""Ordre de montage : on démonte le modèle en pensée, puis on lit l'ordre à l'envers.

Une pièce ne peut être retirée que si son chemin est libre et si ce qui reste tient encore.
Remise dans l'autre sens, elle est donc toujours posable, et reliée à ce qui est déjà
monté. Parmi les pièces retirables, on prend celle que l'ordre souhaité (:attr:`Body.key` :
la hauteur, ou l'étape prévue par l'auteur du set) place en dernier.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from brick_factory.checks.shapes import CELL, STUD_HEIGHT, Shape

if TYPE_CHECKING:
    import numpy as np

#: Directions d'où vient une pièce, par ordre de préférence : (nom, axe, sens du retrait).
DIRECTIONS: tuple[tuple[str, int, int], ...] = (
    ("top", 2, 1),
    ("front", 1, -1),
    ("left", 0, -1),
    ("right", 0, 1),
    ("back", 1, 1),
    ("bottom", 2, -1),
)
#: Même niveau : écart de hauteur admis, en LDU.
_LEVEL = 1.5
#: Poses examinées avant celle de l'auteur quand elle est impossible.
_AUTHOR_WINDOW = 40
#: Couches parmi lesquelles on cherche une pose du même côté (une brique et une plaque).
_BATCH = 16
#: Taille maximale d'un sous-ensemble créé pour débloquer l'ordre.
_MAX_GROUP = 60


@dataclass(frozen=True)
class Body:
    """Ce qu'on pose d'un geste : une pièce, ou un sous-ensemble déjà monté."""

    pieces: tuple[int, ...]
    key: tuple[float, ...]
    """Place souhaitée dans l'ordre de montage."""


@dataclass
class Placement:
    body: int | tuple[int, ...]
    """Rang du corps, ou plusieurs corps à assembler d'abord entre eux."""
    direction: str
    doubt: str = ""
    """``path`` : aucun chemin libre trouvé ; ``floating`` : relié à rien de déjà posé."""


@dataclass(frozen=True, eq=False)
class _Profile:
    """Pour un axe : début et fin de la matière dans chaque colonne, en cellules."""

    corner: tuple[int, int]
    low: np.ndarray
    high: np.ndarray


class Space:
    """Place occupée par les pièces, dans le repère du sous-ensemble en cours."""

    def __init__(self, shapes: dict[int, Shape], matrices: dict[int, np.ndarray]) -> None:
        self.shapes = shapes
        self.matrices = matrices
        self._profiles: dict[tuple[int, int], _Profile] = {}
        self._shared: dict[object, _Profile] = {}
        self._blocks: dict[tuple[int, int, int, int], bool] = {}

    def bottom(self, index: int) -> float:
        """Hauteur du dessous d'une pièce, en LDU."""
        shape = self.shapes.get(index)
        if shape is None:
            return float(self.matrices[index][2, 3])
        profile = self._profile(index, 2)
        return float(profile.low.min()) * CELL

    def box(self, index: int) -> list[tuple[int, int]]:
        """Encombrement d'une pièce, tenons compris, en cellules."""
        z, x = self._profile(index, 2), self._profile(index, 0)
        width, depth = z.low.shape
        (left, front), (_, floor) = z.corner, x.corner
        return [(left, left + width), (front, front + depth), (floor, floor + x.low.shape[1])]

    def _profile(self, index: int, axis: int) -> _Profile:
        import numpy as np

        found = self._profiles.get((index, axis))
        if found is not None:
            return found
        shape, matrix = self.shapes[index], self.matrices[index]
        whole = np.floor(matrix[:3, 3] / CELL + 1e-4)
        rest = matrix[:3, 3] - whole * CELL
        key = (id(shape), axis, *np.round(rest, 1).tolist(), *np.round(matrix[:3, :3], 3).ravel())
        if key not in self._shared:
            self._shared[key] = _measure(shape, matrix[:3, :3], rest, axis)
        base = self._shared[key]
        others = [a for a in range(3) if a != axis]
        u, v = (int(whole[a]) for a in others)
        shift = int(whole[axis])
        moved = _Profile(
            (base.corner[0] + u, base.corner[1] + v), base.low + shift, base.high + shift
        )
        self._profiles[index, axis] = moved
        return moved

    def exact(self, *pieces: int) -> bool:
        """Formes calculées, et non mesurées sur un dessin LDraw."""
        return all(p in self.shapes and self.shapes[p].computed for p in pieces)

    def blocks(self, piece: int, other: int, axis: int, sign: int) -> bool:
        """``other`` gêne ``piece`` quand on la retire dans cette direction."""
        import numpy as np

        if piece not in self.shapes or other not in self.shapes:
            return False
        key = (piece, other, axis, sign)
        if key in self._blocks:
            return self._blocks[key]
        a, b = self._profile(piece, axis), self._profile(other, axis)
        u0, v0 = max(a.corner[0], b.corner[0]), max(a.corner[1], b.corner[1])
        u1 = min(a.corner[0] + a.low.shape[0], b.corner[0] + b.low.shape[0])
        v1 = min(a.corner[1] + a.low.shape[1], b.corner[1] + b.low.shape[1])
        result = False
        if u0 < u1 and v0 < v1:
            exact = self.exact(piece, other)
            # Un dessin mesuré est arrondi, et ses clips se déforment : un frôlement n'est
            # pas un blocage, il faut une vraie part de la pièce.
            slack, enough = 0, 1
            if not exact:
                columns = min(np.count_nonzero(g.low < _VOID) for g in (a, b))
                slack, enough = 2, max(6, int(columns * 0.2))
            ours = (slice(u0 - a.corner[0], u1 - a.corner[0]),
                    slice(v0 - a.corner[1], v1 - a.corner[1]))  # fmt: skip
            theirs = (slice(u0 - b.corner[0], u1 - b.corner[0]),
                      slice(v0 - b.corner[1], v1 - b.corner[1]))  # fmt: skip
            if sign > 0:
                hits = a.low[ours] + slack < b.high[theirs]
            else:
                hits = a.high[ours] - slack > b.low[theirs]
            result = int(np.count_nonzero(hits)) >= enough
        self._blocks[key] = result
        return result


#: Valeur des colonnes vides : ni devant, ni derrière rien.
_VOID = 1 << 28


def _measure(shape: Shape, turn: np.ndarray, rest: np.ndarray, axis: int) -> _Profile:
    import numpy as np

    cells = shape.origin + (np.argwhere(shape.solid) + 0.5) * CELL
    if len(shape.studs):
        # Chaque tenon : un cylindre un peu plus fin que le vrai, qui passe dans son logement.
        turns = np.arange(8) * np.pi / 4
        disc = [(0.0, 0.0)] + [(r * np.cos(t), r * np.sin(t)) for r in (2.0, 4.0) for t in turns]
        extra = []
        for base, way in zip(shape.studs, shape.directions, strict=True):
            helper = np.array([1.0, 0, 0]) if abs(way[0]) < 0.9 else np.array([0, 1.0, 0])
            side = np.cross(way, helper)
            side /= np.linalg.norm(side)
            third = np.cross(way, side)
            for h in (1.0, STUD_HEIGHT - 1.0):
                extra += [base + way * h + side * p + third * q for p, q in disc]
        cells = np.concatenate([cells, np.array(extra)])
    index = np.floor((cells @ turn.T + rest) / CELL + 1e-4).astype(np.int64)
    others = [a for a in range(3) if a != axis]
    flat, along = index[:, others], index[:, axis]
    corner = flat.min(axis=0)
    size = flat.max(axis=0) - corner + 1
    column = (flat[:, 0] - corner[0]) * size[1] + flat[:, 1] - corner[1]
    low = np.full(int(size[0] * size[1]), _VOID, dtype=np.int64)
    high = np.full(int(size[0] * size[1]), -_VOID, dtype=np.int64)
    np.minimum.at(low, column, along)
    np.maximum.at(high, column, along + 1)
    grid = (int(size[0]), int(size[1]))
    return _Profile((int(corner[0]), int(corner[1])), low.reshape(grid), high.reshape(grid))


def assembly_order(
    bodies: Sequence[Body],
    links: Iterable[tuple[int, int]],
    space: Space,
    authored: bool = False,
) -> list[Placement]:
    """Ordre de pose des corps. ``links`` : paires de pièces emboîtées.

    ``authored`` : ``key[0]`` est l'étape prévue par l'auteur du modèle, à respecter.
    Sinon ``key[1]`` est la couche, et l'ordre peut s'en écarter.
    """
    return _Dismantler(bodies, links, space, authored).order() if bodies else []


def _first(placement: Placement) -> int:
    return placement.body[0] if isinstance(placement.body, tuple) else placement.body


class _Dismantler:
    def __init__(
        self,
        bodies: Sequence[Body],
        links: Iterable[tuple[int, int]],
        space: Space,
        authored: bool,
    ) -> None:
        import numpy as np

        self.authored = authored
        self.last = "top"
        self.bodies = bodies
        self.space = space
        self.owner = {p: n for n, body in enumerate(bodies) for p in body.pieces}
        self.joined: dict[int, set[int]] = {n: set() for n in range(len(bodies))}
        for a, b in links:
            if a in self.owner and b in self.owner and self.owner[a] != self.owner[b]:
                self.joined[self.owner[a]].add(self.owner[b])
                self.joined[self.owner[b]].add(self.owner[a])
        self.ranked = sorted(range(len(bodies)), key=lambda n: bodies[n].key)
        #: Rien n'est connu de leurs liaisons : posés quand l'ordre souhaité le dit.
        self.loose = {n for n in self.ranked if not self.joined[n]}
        first = next((n for n in self.ranked if n not in self.loose), self.ranked[0])
        self.bottoms = [min(space.bottom(p) for p in body.pieces) for body in bodies]
        self.anchors = {n for n in self.ranked if self.bottoms[n] <= self.bottoms[first] + _LEVEL}
        self.anchors.add(first)
        self.remaining = set(self.ranked)
        self.pieces = np.array([p for p in self.owner if p in space.shapes], dtype=np.int64)
        self.boxes = np.array([space.box(int(p)) for p in self.pieces]).reshape(-1, 3, 2)
        self.row = {int(p): r for r, p in enumerate(self.pieces)}
        self._facing: dict[tuple[int, int], list[int]] = {}

    def order(self) -> list[Placement]:
        removed = []
        while self.remaining:
            placement = self._next()
            gone = placement.body if isinstance(placement.body, tuple) else (placement.body,)
            self.remaining -= set(gone)
            self.ranked = [n for n in self.ranked if n in self.remaining]
            removed.append(placement)
        return removed[::-1]

    def _next(self) -> Placement:
        """Prochain corps à retirer, donc dernier à poser parmi ceux qui restent."""
        if len(self.ranked) == 1:
            return Placement(self.ranked[0], "top")
        return self._follow_author() if self.authored else self._by_layers()

    def _by_layers(self) -> Placement:
        top = self.bodies[self.ranked[-1]].key[1]
        near = [n for n in reversed(self.ranked) if self.bodies[n].key[1] >= top - _BATCH]
        single = self._single(near) or self._block(near)
        if single is None:
            rest = [n for n in reversed(self.ranked) if self.bodies[n].key[1] < top - _BATCH]
            single = self._single(rest) or self._block(rest)
        if single is not None:
            self.last = single.direction
            return single
        standing = (n for n in reversed(self.ranked) if not self._held_by(n, stop=True))
        n = next(standing, None)
        if n is not None:
            return Placement(n, self._best_way(n), "path")
        return Placement(self.ranked[-1], "top", "floating")

    def _single(self, candidates: list[int]) -> Placement | None:
        """Un corps retirable, de préférence du même côté du modèle que le précédent."""
        found: Placement | None = None
        for n in candidates:
            if self._held_by(n, stop=True):
                continue
            free = self._way_out((n,))
            if free and (free == "bottom") == (self.last == "bottom"):
                return Placement(n, free)
            if free and found is None:
                # Retourner le modèle à chaque pièce serait pénible : on ne change de côté
                # que s'il ne reste rien à faire de celui-ci à cette hauteur.
                found = Placement(n, free)
        return found

    def _block(self, candidates: list[int]) -> Placement | None:
        """Un corps et tout ce qu'il retient, à monter à part puis à poser d'un bloc."""
        for n in candidates:
            group = (n, *self._held_by(n))
            if 1 < len(group) <= min(_MAX_GROUP, len(self.ranked) // 2):
                free = self._way_out(group)
                if free:
                    return Placement(tuple(sorted(group, key=lambda m: self.bodies[m].key)), free)
        return None

    def _hangs(self, group: tuple[int, ...]) -> bool:
        """Rien ne porte ces corps par en dessous : on les pose en retournant le modèle."""
        members = set(group)
        return not any(
            n in self.anchors
            or any(
                m in self.remaining and m not in members and self.bottoms[m] < self.bottoms[n] - 1
                for m in self.joined[n]
            )
            for n in group
        )

    def _follow_author(self) -> Placement:
        """Suit l'ordre de l'auteur ; les contrôles départagent les poses d'une étape.

        On ne puise dans les étapes d'avant que si l'auteur a prévu une pose impossible à
        coup sûr : une pièce mesurée dans LDraw ne suffit pas à le contredire.
        """
        first: int | None = None
        beyond = 0
        for n in reversed(self.ranked):
            if first is not None and self.bodies[n].key[0] < self.bodies[first].key[0]:
                if not beyond and not self._surely_blocked(first):
                    break
                beyond += 1
                if beyond > _AUTHOR_WINDOW:
                    break
            if self._held_by(n, stop=True):
                continue
            free = self._way_out((n,))
            if free:
                return Placement(n, free)
            first = n if first is None else first
        if first is None:
            return Placement(self.ranked[-1], self._best_way(self.ranked[-1]), "floating")
        return Placement(first, self._best_way(first), "path")

    def _best_way(self, n: int) -> str:
        """Direction la moins encombrée, d'abord par des pièces de forme exacte."""
        return min(DIRECTIONS, key=lambda d: self._obstacles(n, d[1], d[2]))[0]

    def _surely_blocked(self, n: int) -> bool:
        return all(self._obstacles(n, axis, sign)[0] for _, axis, sign in DIRECTIONS)

    def _obstacles(self, n: int, axis: int, sign: int) -> tuple[int, int]:
        """Paires qui se gênent : entre formes exactes, puis en tout."""
        hits = [
            self.space.exact(p, q)
            for p in self.bodies[n].pieces
            for q in self._neighbours(p, axis)
            if self.owner[q] in self.remaining
            and self.owner[q] != n
            and self.space.blocks(p, q, axis, sign)
        ]
        return sum(hits), len(hits)

    def _held_by(self, gone: int, stop: bool = False) -> list[int]:
        """Corps qui ne tiendraient plus à rien sans ``gone`` (``stop`` : au moins un)."""
        falling: set[int] = set()
        safe: set[int] = set()
        for start in self.joined[gone]:
            if start not in self.remaining or start in falling or start in safe:
                continue
            seen, stack, held = {start, gone}, [start], False
            while stack:
                n = stack.pop()
                if n in self.anchors or n in safe:
                    held = True
                    break
                for m in sorted(self.joined[n], key=lambda m: self.bodies[m].key, reverse=True):
                    if m in self.remaining and m not in seen:
                        seen.add(m)
                        stack.append(m)
            if held:
                safe.add(start)
            else:
                falling |= seen - {gone}
                if stop:
                    break
        return sorted(falling)

    def _way_out(self, group: tuple[int, ...]) -> str:
        """Direction dans laquelle ces corps sortent sans rien toucher, ou ``""``."""
        for name, axis, sign in DIRECTIONS:
            if name == "bottom" and not (self.authored or self._hangs(group)):
                continue
            if not self._blocked(group, axis, sign):
                return name
        return ""

    def _blocked(self, group: tuple[int, ...], axis: int, sign: int) -> bool:
        members = set(group)
        for n in group:
            for piece in self.bodies[n].pieces:
                for other in self._neighbours(piece, axis):
                    owner = self.owner[other]
                    if (
                        owner in self.remaining
                        and owner not in members
                        and self.space.blocks(piece, other, axis, sign)
                    ):
                        return True
        return False

    def _neighbours(self, piece: int, axis: int) -> list[int]:
        """Pièces dont l'ombre, le long de cet axe, croise celle de ``piece``."""
        import numpy as np

        if piece not in self.row:
            return []
        key = (piece, axis)
        if key not in self._facing:
            own = self.boxes[self.row[piece]]
            hit = np.ones(len(self.pieces), dtype=bool)
            for a in range(3):
                if a != axis:
                    hit &= (self.boxes[:, a, 0] < own[a, 1]) & (own[a, 0] < self.boxes[:, a, 1])
            self._facing[key] = [int(p) for p in self.pieces[hit] if p != piece]
        return self._facing[key]
