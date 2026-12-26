"""Pose des pièces dans la grille : pentes, briques, plaques, puis réparations.

Méthode gloutonne, couche par couche (plan v3, section 7) : à chaque endroit on
choisit la plus grande pièce qui convient, en préférant celles qui relient plusieurs
pièces d'en dessous (joints croisés). Une partie qui flotte est défaite et refaite
autrement, comme dans la méthode « delete and rebuild » de BrickGPT.
"""

from __future__ import annotations

import random
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache
from typing import TYPE_CHECKING

from brick_factory.engine.form import ANY, FINE, Form
from brick_factory.parts.catalog import catalog
from brick_factory.parts.spec import Family, PartSpec

if TYPE_CHECKING:
    import numpy as np

    from brick_factory.engine.stock import Stock

#: Hauteur d'une brique, en plaques.
BAND = 3
#: Plus grandes pièces posées par le moteur (les autres servent peu et se déforment en ABS).
_MAX_BRICK = 8
_MAX_PLATE = 48
_SLOPE_FAMILIES = (Family.SLOPE, Family.SLOPE_INVERTED)

Cell = tuple[int, int, int]


@dataclass(frozen=True, slots=True)
class Placed:
    """Pièce posée : coin et emprise après rotation, en cellules."""

    spec: PartSpec
    x: int
    y: int
    z: int
    width: int
    depth: int
    rot: int
    tint: int

    @property
    def top(self) -> int:
        return self.z + self.spec.plates

    def columns(self) -> list[tuple[int, int, bool, bool]]:
        """(x, y, porte un tenon, se pose sur un tenon) de chaque colonne."""
        family, rows = self.spec.family, self.spec.slope_rows
        result = []
        for i in range(self.width):
            for j in range(self.depth):
                row = _row(self.rot, i, j, self.width, self.depth)
                carries = self.spec.studs and (family is not Family.SLOPE or row >= rows)
                receives = family is not Family.SLOPE_INVERTED or row >= rows
                result.append((self.x + i, self.y + j, carries, receives))
        return result


def _row(rot: int, i: int, j: int, width: int, depth: int) -> int:
    """Rangée d'une pente (0 = bas de la pente) après rotation (sens direct)."""
    return {0: j, 90: width - 1 - i, 180: depth - 1 - j, 270: i}[rot]


@cache
def _sizes(family: Family, plates: int) -> dict[tuple[int, int], PartSpec]:
    """Pièces droites d'une famille, par (largeur, longueur), dans les deux sens."""
    limit = _MAX_BRICK * 2 if family is Family.BRICK else _MAX_PLATE
    found = {}
    for spec in catalog():
        if spec.family is family and spec.plates == plates:
            small, large = sorted((spec.studs_x, spec.studs_y))
            if small * large <= limit and large <= 12 and (family is not Family.BRICK or small < 3):
                found[small, large] = found[large, small] = spec
    return found


class Layout:
    """Grille en cours de remplissage."""

    def __init__(
        self,
        form: Form,
        phase: int,
        seed: int,
        *,
        tiles: bool,
        stock: Stock | None = None,
        fixed: Iterable[Placed] = (),
    ) -> None:
        """``stock`` : pièces permises, comptées. ``fixed`` : pièces d'un mécanisme, déjà
        posées et jamais déplacées."""
        import numpy as np

        self.full = form.full.copy()
        self.kept_clear = form.clear
        """Cellules à laisser vides : le passage d'un axe, le débattement d'une roue."""
        self.tint = form.tint
        self.phase = phase
        self.seed = seed
        self.tiles = tiles
        self.rng = random.Random(seed)
        self.stock = stock
        self.pieces: dict[int, Placed] = {}
        self._next = 0
        shape = self.full.shape
        self.owner = np.full(shape, -1, dtype=np.int32)
        self.carrier = np.full(shape, -1, dtype=np.int32)
        """Pièce qui offre un tenon au-dessus de la cellule."""
        self.seat = np.full(shape, -1, dtype=np.int32)
        """Pièce qui se pose sur un tenon par le dessous de la cellule."""
        self.fixed = frozenset(self.add(piece) for piece in fixed)

    # --- Poser et retirer ------------------------------------------------------

    def add(self, piece: Placed) -> int:
        number = self._next
        self._next += 1
        self.pieces[number] = piece
        self._write(piece, number)
        return number

    def remove(self, number: int) -> None:
        self._write(self.pieces.pop(number), -1)

    def _write(self, piece: Placed, number: int) -> None:
        if self.stock is not None:
            self.stock.move(piece.spec, piece.tint, -1 if number >= 0 else 1)
        for x, y, carries, receives in piece.columns():
            self.owner[x, y, piece.z : piece.top] = number
            if carries:
                self.carrier[x, y, piece.top - 1] = number
            if receives:
                self.seat[x, y, piece.z] = number

    # --- Liaisons --------------------------------------------------------------

    def links(self) -> dict[tuple[int, int], int]:
        """Tenons communs par paire (dessous, dessus)."""
        import numpy as np

        below, above = self.carrier[:, :, :-1], self.seat[:, :, 1:]
        both = (below >= 0) & (above >= 0)
        pairs, counts = np.unique(
            np.stack([below[both], above[both]], axis=1), axis=0, return_counts=True
        )
        return {(int(a), int(b)): int(n) for (a, b), n in zip(pairs, counts, strict=True)}

    def floating(self) -> list[set[int]]:
        """Groupes de pièces reliés à rien qui touche la table, du plus grand au plus petit."""
        parent = {i: i for i in self.pieces}

        def root(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        for a, b in self.links():
            parent[root(a)] = root(b)
        groups: dict[int, set[int]] = defaultdict(set)
        for i in self.pieces:
            groups[root(i)].add(i)
        # Un seul groupe est « le modèle » : le plus grand de ceux qui sont posés.
        ordered = sorted(groups.values(), key=len, reverse=True)
        posed = [g for g in ordered if any(self.pieces[i].z == 0 for i in g)]
        main = posed[0] if posed else ordered[0]
        return [g for g in ordered if g is not main]

    def loose(self) -> list[int]:
        """Pièces de plusieurs tenons retenues par un seul."""
        held: dict[int, int] = defaultdict(int)
        for (a, b), count in self.links().items():
            held[a] += count
            held[b] += count
        return [
            i for i, p in self.pieces.items() if p.width * p.depth > 1 and p.z > 0 and held[i] < 2
        ]

    def gaps(self) -> np.ndarray:
        """Cellules restées vides : avec un stock compté, il peut manquer une pièce."""
        result: np.ndarray = self.full & (self.owner < 0)
        return result

    # --- Remplir ---------------------------------------------------------------

    def fill(self) -> None:
        """Remplit toutes les cellules libres, de bas en haut."""
        for z in range(self.full.shape[2]):
            if (z - self.phase) % BAND == 0 and z + BAND <= self.full.shape[2]:
                self._fill_level(z, BAND, Family.BRICK)
            if self.tiles:
                self._fill_level(z, 1, Family.TILE)
            self._fill_level(z, 1, Family.PLATE)

    def _free(self, z: int, height: int) -> tuple[np.ndarray, np.ndarray]:
        """Colonnes où une pièce de cette hauteur peut aller, et leur teinte."""
        import numpy as np

        levels = slice(z, z + height)
        free = (self.full[:, :, levels] & (self.owner[:, :, levels] < 0)).all(axis=2)
        shades = self.tint[:, :, levels]
        tint = shades.max(axis=2)
        # Deux teintes visibles sur la hauteur : il faudra des plaques.
        same = ((shades == tint[:, :, None]) | (shades == ANY)).all(axis=2)
        return free & same, np.where(free, tint, ANY)

    def _bare(self, z: int) -> np.ndarray:
        """Cellules du niveau ``z`` sans rien au-dessus."""
        import numpy as np

        if z + 1 >= self.full.shape[2]:
            return np.ones(self.full.shape[:2], dtype=bool)
        result: np.ndarray = ~self.full[:, :, z + 1] & (self.owner[:, :, z + 1] < 0)
        return result

    def _fill_level(self, z: int, height: int, family: Family) -> None:
        import numpy as np

        free, tint = self._free(z, height)
        if self.tiles:
            bare = self._bare(z + height - 1)
            if family is Family.BRICK:
                free &= ~bare  # le dessus sera fait d'une tuile
            elif family is Family.TILE:
                free &= bare & (self.carrier[:, :, z - 1] >= 0) if z else np.zeros_like(free)
        if not free.any():
            return
        below = self.carrier[:, :, z - 1] if z else np.full(free.shape, -1)
        top = z + height
        above = self.seat[:, :, top] if top < self.full.shape[2] else np.full(free.shape, -1)
        self._tile(free, tint, below, above, z, _sizes(family, height))

    def _tile(
        self,
        free: np.ndarray,
        tint: np.ndarray,
        below: np.ndarray,
        above: np.ndarray,
        z: int,
        sizes: dict[tuple[int, int], PartSpec],
    ) -> None:
        """Pave une couche. Les cellules sans appui passent d'abord."""
        import numpy as np
        from scipy.ndimage import distance_transform_cdt

        held = (below >= 0) | (above >= 0)
        hanging = np.zeros(free.shape, dtype=int)
        if z and held.any():
            hanging = np.where(held, 0, distance_transform_cdt(~held, metric="taxicab"))
        cells = np.argwhere(free)
        # Une couche sur deux est parcourue dans l'autre sens : les joints se croisent.
        primary = 0 if (z // BAND + z) % 2 else 1
        flip = np.array([self.rng.choice((1, -1)), self.rng.choice((1, -1))])
        scan = cells * flip
        order = np.lexsort((scan[:, 1 - primary], scan[:, primary], -hanging[tuple(cells.T)]))
        # Listes Python : bien plus rapides que NumPy case par case.
        colour = [
            [int(t) if f else None for f, t in zip(row_f, row_t, strict=True)]
            for row_f, row_t in zip(free.tolist(), tint.tolist(), strict=True)
        ]
        under, over = below.tolist(), above.tolist()
        widest = max(w for w, _ in sizes)
        for x, y in cells[order].tolist():
            if colour[x][y] is None:
                continue
            best, best_score = None, -1e9
            for sx in (1, -1):
                for sy in (1, -1):
                    for box, shade in self._boxes(colour, x, y, sx, sy, widest, sizes):
                        score = self._score(box, under, over, z)
                        if self.stock is not None:
                            found = self.stock.pick(sizes[box[2], box[3]], shade)
                            if found is None:
                                continue
                            shade, distance = found
                            score -= distance
                        if score > best_score:
                            best, best_score = (box, shade), score
            if best is None:  # il ne reste rien dans le stock pour cet endroit
                assert self.stock is not None  # sinon, une pièce 1 × 1 convient toujours
                colour[x][y] = None
                continue
            (x0, y0, width, depth), shade = best
            spec = sizes[width, depth]
            rot = 0 if width == spec.studs_x else 90
            self.add(Placed(spec, x0, y0, z, width, depth, rot, shade))
            for i in range(x0, x0 + width):
                for j in range(y0, y0 + depth):
                    colour[i][j] = None

    @staticmethod
    def _boxes(
        colour: list[list[int | None]],
        x: int,
        y: int,
        sx: int,
        sy: int,
        widest: int,
        sizes: dict[tuple[int, int], PartSpec],
    ) -> Iterable[tuple[tuple[int, int, int, int], int]]:
        """Rectangles libres et d'une seule teinte dont (x, y) est un coin."""
        shade = colour[x][y]
        assert shade is not None
        reach = widest
        size_x, size_y = len(colour), len(colour[0])
        for i in range(widest):
            cx = x + sx * i
            if not 0 <= cx < size_x:
                return
            line, run = colour[cx], 0
            while run < reach:
                cy = y + sy * run
                if not 0 <= cy < size_y:
                    break
                value = line[cy]
                if value is None or (value != shade and value != ANY and shade != ANY):
                    break
                if shade == ANY and value != ANY:
                    if i or run > 1:  # une cellule cachée ne prend pas la teinte d'une autre
                        break
                    shade = value
                run += 1
            if run == 0:
                return
            reach = run
            for depth in range(1, run + 1):
                if (i + 1, depth) in sizes:
                    yield (min(x, cx), min(y, y + sy * (depth - 1)), i + 1, depth), shade

    def _score(
        self, box: tuple[int, int, int, int], under: list[list[int]], over: list[list[int]], z: int
    ) -> float:
        x, y, width, depth = box
        area = width * depth
        touched = [under[i][j] for i in range(x, x + width) for j in range(y, y + depth)]
        touched += [over[i][j] for i in range(x, x + width) for j in range(y, y + depth)]
        studs = [n for n in touched if n >= 0]
        bonds = len(set(studs))
        score = area + 2.5 * min(bonds, 4) + self.rng.random() * 2
        if z and not studs:
            score -= 12
        elif z and len(studs) == 1 and area > 1:
            score -= 5
        return score

    # --- Réparer ---------------------------------------------------------------

    def repair(self, rounds: int) -> None:
        """Défait et refait autour de ce qui flotte ou tient mal, tant que cela aide."""
        state = self._faults()
        for attempt in range(rounds):
            if state == (0, 0, 0):
                return
            groups = self.floating()
            loose = self.loose()
            if groups:
                targets = self.rng.choice(groups)
            elif state[1]:
                targets = self._around_a_gap()
            else:
                targets = {self.rng.choice(loose)}
            saved = dict(self.pieces)
            self._reopen(targets, margin=1 + attempt % 4)
            self.fill()
            after = self._faults()
            if after <= state:
                state = after
            else:
                self._restore(saved)

    def _faults(self) -> tuple[int, int, int]:
        empty = 0 if self.stock is None else int(self.gaps().sum())
        return sum(len(g) for g in self.floating()), empty, len(self.loose())

    def _around_a_gap(self) -> set[int]:
        import numpy as np

        x, y, z = self.rng.choice(np.argwhere(self.gaps()).tolist())
        near = self.owner[max(0, x - 2) : x + 3, max(0, y - 2) : y + 3, max(0, z - 1) : z + 2]
        return {int(i) for i in np.unique(near) if i >= 0}

    def _reopen(self, targets: set[int], margin: int) -> None:
        import numpy as np

        pieces = [self.pieces[i] for i in targets]
        if len(pieces) > 12:
            pieces = self.rng.sample(pieces, 12)
        near: set[int] = set()
        for p in pieces:
            region = self.owner[
                max(0, p.x - margin) : p.x + p.width + margin,
                max(0, p.y - margin) : p.y + p.depth + margin,
                max(0, p.z - BAND) : p.top + BAND,
            ]
            near.update(int(i) for i in np.unique(region) if i >= 0)
        for number in near - self.fixed:
            if self.pieces[number].spec.family not in _SLOPE_FAMILIES:
                self.remove(number)

    def _restore(self, saved: dict[int, Placed]) -> None:
        for number in [i for i in self.pieces if i not in saved]:
            self.remove(number)
        for number, piece in saved.items():
            if number not in self.pieces:
                self.pieces[number] = piece
                self._write(piece, number)

    def reinforce(self) -> int:
        """Relie ce qui flotte encore par une plaque de plus, dessus ou dessous."""
        added = 0
        for _ in range(200):
            groups = self.floating()
            if not groups:
                break
            if not any(self._bridge(group) for group in groups):
                break
            added += 1
        return added

    def _bridge(self, group: set[int]) -> bool:
        """Plaque la plus petite qui prend ce groupe et une pièce d'un autre."""
        sizes = sorted(_sizes(Family.PLATE, 1).items(), key=lambda s: (s[0][0] * s[0][1], s[0]))
        shape = self.full.shape
        for (width, depth), spec in sizes:
            for number in group:
                piece = self.pieces[number]
                tint = piece.tint
                if self.stock is not None:
                    if (found := self.stock.pick(spec, tint)) is None:
                        continue
                    tint = found[0]
                for z, contact, level in (
                    (piece.top, self.carrier, piece.top - 1),
                    (piece.z - 1, self.seat, piece.z),
                ):
                    if not 0 <= z < shape[2]:
                        continue
                    for x in range(max(0, piece.x - width + 1), piece.x + piece.width):
                        for y in range(max(0, piece.y - depth + 1), piece.y + piece.depth):
                            if x + width > shape[0] or y + depth > shape[1]:
                                continue
                            area = (slice(x, x + width), slice(y, y + depth))
                            if (self.owner[(*area, z)] >= 0).any() or (
                                self.kept_clear is not None and self.kept_clear[(*area, z)].any()
                            ):
                                continue
                            joined = {int(i) for i in contact[(*area, level)].ravel() if i >= 0}
                            if joined & group and joined - group:
                                rot = 0 if width == spec.studs_x else 90
                                self.full[(*area, z)] = True
                                self.add(Placed(spec, x, y, z, width, depth, rot, tint))
                                return True
        return False

    # --- Pentes ----------------------------------------------------------------

    def add_slopes(self, form: Form, solid: np.ndarray) -> None:
        """Pose une pente là où elle suit mieux la forme que l'escalier de plaques.

        ``solid`` : la forme avant évidement.
        """
        import numpy as np

        size_z = self.full.shape[2]
        strips: list[tuple[float, _Strip]] = []
        for z in range(self.phase, size_z - BAND + 1, BAND):
            fine = _band(form.fine, z)
            stairs = _band_cells(solid, z)
            for family in _SLOPE_FAMILIES:
                for rows in (1, 2):
                    for rot in (0, 90, 180, 270):
                        strips += self._strips(fine, stairs, solid, z, family, rows, rot)
        strips.sort(key=lambda s: -s[0])
        chosen: dict[tuple[Family, int, int, int, int, int], list[int]] = defaultdict(list)
        taken = np.zeros(self.full.shape, dtype=bool)
        for _, strip in strips:
            area = (*strip.area, slice(strip.z, strip.z + BAND))
            if taken[area].any():
                continue
            taken[area] = True
            along, across = (strip.y, strip.x) if strip.rot % 180 == 0 else (strip.x, strip.y)
            key = (strip.family, strip.rows, strip.rot, strip.z, along, strip.tint)
            chosen[key].append(across)
        for (family, rows, rot, z, along, tint), positions in chosen.items():
            for start, width in _runs(sorted(positions), _slope_widths(family, rows)):
                spec = _slope_spec(family, rows, width)
                x, y = (start, along) if rot % 180 == 0 else (along, start)
                size = (width, rows + 1) if rot % 180 == 0 else (rows + 1, width)
                shade = tint
                if self.stock is not None:
                    if (left := self.stock.pick(spec, tint)) is None:
                        continue  # l'escalier de plaques fera l'affaire
                    shade = left[0]
                piece = Placed(spec, x, y, z, *size, rot, shade)
                self.full[x : x + size[0], y : y + size[1], z : z + BAND] = True
                self.add(piece)

    def _strips(
        self,
        fine: np.ndarray,
        stairs: np.ndarray,
        solid: np.ndarray,
        z: int,
        family: Family,
        rows: int,
        rot: int,
    ) -> list[tuple[float, _Strip]]:
        """Bandes d'un tenon de large où la pente gagne en fidélité."""
        import numpy as np

        depth = rows + 1
        size = (1, depth) if rot % 180 == 0 else (depth, 1)
        span = (self.full.shape[0] - size[0] + 1, self.full.shape[1] - size[1] + 1)
        if min(span) < 1:
            return []
        mask = slope_mask(family, rows, rot)
        gain = np.zeros(span)
        before = np.zeros(span)
        possible = np.ones(span, dtype=bool)
        shade = np.full(span, ANY)
        full = self.full[:, :, z : z + BAND]
        busy = (self.owner[:, :, z : z + BAND] >= 0).any(axis=2)
        if self.kept_clear is not None:
            busy |= self.kept_clear[:, :, z : z + BAND].any(axis=2)
        tint = self.tint[:, :, z : z + BAND].max(axis=2)
        over = solid[:, :, z + BAND] if z + BAND < solid.shape[2] else None
        under = solid[:, :, z - 1] if z else None
        for i in range(size[0]):
            for j in range(size[1]):
                row = _row(rot, i, j, *size)
                window = (slice(i, i + span[0]), slice(j, j + span[1]))
                error = (fine[window] ^ mask[i, j]).sum(axis=(2, 3, 4))
                steps = (fine[window] ^ stairs[window]).sum(axis=(2, 3, 4))
                before += steps
                gain += steps - error
                possible &= ~busy[window]
                if row >= rows:
                    possible &= full[window].all(axis=2)
                elif family is Family.SLOPE:
                    # Rien au-dessus de la partie inclinée, et la forme passe bien par là.
                    possible &= fine[window].any(axis=(2, 3, 4))
                    if over is not None:
                        possible &= ~over[window]
                else:
                    possible &= full[(*window, BAND - 1)]
                    if under is not None:
                        possible &= ~under[window]
                    else:
                        possible &= False
                own = tint[window]
                clash = (own != ANY) & (shade != ANY) & (own != shade)
                possible &= ~clash
                shade = np.where(shade == ANY, own, shade)
        found = np.argwhere(possible & (gain > 0.02 * mask.size) & (gain > 0.2 * before))
        return [
            (
                float(gain[x, y]) / depth,
                _Strip(family, rows, rot, int(x), int(y), z, int(shade[x, y])),
            )
            for x, y in found
        ]


@dataclass(frozen=True, slots=True)
class _Strip:
    family: Family
    rows: int
    rot: int
    x: int
    y: int
    z: int
    tint: int

    @property
    def area(self) -> tuple[slice, slice]:
        size = (1, self.rows + 1) if self.rot % 180 == 0 else (self.rows + 1, 1)
        return slice(self.x, self.x + size[0]), slice(self.y, self.y + size[1])


def _band(fine: np.ndarray, z: int) -> np.ndarray:
    """Points de mesure d'une hauteur de brique, rangés [x, y, i, j, k]."""
    fx, fy, fz = FINE
    part = fine[:, :, z * fz : (z + BAND) * fz]
    size_x, size_y = part.shape[0] // fx, part.shape[1] // fy
    return part.reshape(size_x, fx, size_y, fy, BAND * fz).transpose(0, 2, 1, 3, 4)


def _band_cells(full: np.ndarray, z: int) -> np.ndarray:
    import numpy as np

    part = np.repeat(full[:, :, z : z + BAND], FINE[2], axis=2)
    result: np.ndarray = np.broadcast_to(
        part[:, :, None, None, :], (*part.shape[:2], FINE[0], FINE[1], part.shape[2])
    )
    return result


@cache
def slope_mask(family: Family, rows: int, rot: int) -> np.ndarray:
    """Matière d'une bande de pente, aux points de mesure : [i, j, x, y, z]."""
    import numpy as np

    fx, fy, fz = FINE
    depth = rows + 1
    y = (np.arange(depth * fy) + 0.5) / fy  # en tenons depuis l'avant
    z = (np.arange(BAND * fz) + 0.5) / fz  # en plaques
    line, height = np.meshgrid(y, z, indexing="ij")
    if family is Family.SLOPE:
        profile = height < 0.5 + line / rows * (BAND - 0.5)
    else:
        profile = height > (BAND - 0.5) * (1 - line / rows)
    solid = np.broadcast_to(profile[None], (fx, *profile.shape))
    turned = np.rot90(solid, rot // 90, axes=(0, 1))
    size = (1, depth) if rot % 180 == 0 else (depth, 1)
    result: np.ndarray = turned.reshape(size[0], fx, size[1], fy, BAND * fz).transpose(
        0, 2, 1, 3, 4
    )
    return result


@cache
def _slope_widths(family: Family, rows: int) -> tuple[int, ...]:
    widths = {s.studs_x for s in catalog() if s.family is family and s.slope_rows == rows}
    return tuple(sorted(widths, reverse=True))


def _slope_spec(family: Family, rows: int, width: int) -> PartSpec:
    return next(
        s for s in catalog() if s.family is family and s.slope_rows == rows and s.studs_x == width
    )


def _runs(positions: list[int], widths: tuple[int, ...]) -> list[tuple[int, int]]:
    """Découpe des positions voisines en largeurs de pièces existantes."""
    result = []
    index = 0
    while index < len(positions):
        length = 1
        while index + length < len(positions) and positions[index + length] == (
            positions[index] + length
        ):
            length += 1
        start = positions[index]
        index += length
        while length:
            width = next(w for w in widths if w <= length)
            result.append((start, width))
            start += width
            length -= width
    return result
