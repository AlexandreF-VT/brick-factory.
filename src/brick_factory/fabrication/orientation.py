"""Sens d'impression d'une pièce, et besoin de supports.

Les pièces du catalogue gardent leur sens de construction, tenons vers le haut : c'est
celui que règlent les éprouvettes. Les autres (conversions LDraw) sont essayées sur leurs
six faces. Le jugement se fait sur une grille de 0,4 mm, couche par couche : une couche
qui commence dans le vide, ou qui avance trop loin sans appui, demande un support. Un
plafond tenu des deux côtés est un pont : l'imprimante sait le faire.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from brick_factory.geometry.voxels import solid_grid

if TYPE_CHECKING:
    import numpy as np
    import trimesh

CELL_MM = 0.4
_MAX_CELLS = 6_000_000
BRIDGE_MM = 24.0
"""Portée d'un pont acceptée entre deux appuis."""
OVERHANG_MM = 1.6
"""Avancée dans le vide acceptée au-delà de la pente à 45°."""
UNSUPPORTED_MM2 = 2.0
"""Surface dans le vide à partir de laquelle il faut un support."""
_FIRST_CONTACT_MM2 = 25.0

#: Rotations (axe, degrés) qui posent chacune des six faces sur le plateau.
_TURNS: tuple[tuple[str, int], ...] = (
    ("x", 0), ("x", 180), ("x", 90), ("x", -90), ("y", 90), ("y", -90),
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class Pose:
    """Sens retenu : matrice 3 × 3, et ce qu'elle laisse dans le vide."""

    turn: tuple[str, int]
    unsupported_mm2: float
    contact_mm2: float
    height_mm: float

    @property
    def supports(self) -> bool:
        return self.unsupported_mm2 > UNSUPPORTED_MM2

    @property
    def cost(self) -> float:
        lack = max(0.0, 1.0 - self.contact_mm2 / _FIRST_CONTACT_MM2)
        # Tenons vers le haut tant que rien ne s'y oppose : ils sortent plus ronds.
        turned = 0.0 if self.turn[1] == 0 else 15.0
        return 3.0 * self.unsupported_mm2 + 30.0 * lack + 0.3 * self.height_mm + turned


def turn_matrix(turn: tuple[str, int]) -> np.ndarray:
    import numpy as np

    angle = np.radians(turn[1])
    c, s = round(float(np.cos(angle))), round(float(np.sin(angle)))
    if turn[0] == "x":
        return np.array([[1.0, 0, 0], [0, c, -s], [0, s, c]])
    return np.array([[c, 0, s], [0, 1.0, 0], [-s, 0, c]])


def choose_pose(mesh: trimesh.Trimesh, keep_upright: bool) -> Pose:
    turns = _TURNS[:1] if keep_upright else _TURNS
    return min((judge(mesh, turn) for turn in turns), key=lambda pose: pose.cost)


def judge(mesh: trimesh.Trimesh, turn: tuple[str, int]) -> Pose:
    """Mesure ce que ce sens laisse sans appui."""
    import numpy as np

    triangles = np.asarray(mesh.triangles) @ turn_matrix(turn).T
    low, high = triangles.min(axis=(0, 1)), triangles.max(axis=(0, 1))
    size = high - low
    cell = max(CELL_MM, float(np.prod(size) / _MAX_CELLS) ** (1 / 3))
    # Une case vide autour : les décalages ne font pas le tour de la grille.
    shape = [int(n) for n in np.ceil(size / cell)]
    grid = np.zeros((shape[0] + 2, shape[1] + 2, shape[2]), dtype=bool)
    grid[1:-1, 1:-1] = solid_grid(
        triangles, (low[0], low[1], low[2]), (cell, cell, cell), (shape[0], shape[1], shape[2])
    )
    return Pose(
        turn=turn,
        unsupported_mm2=float(_unsupported(grid, cell)) * cell * cell,
        contact_mm2=float(grid[:, :, 0].sum()) * cell * cell,
        height_mm=float(size[2]),
    )


def _spread(cells: np.ndarray) -> np.ndarray:
    """Cases touchées par une avancée d'une case dans les huit directions."""
    import numpy as np

    wide = cells | np.roll(cells, 1, 0) | np.roll(cells, -1, 0)
    result: np.ndarray = wide | np.roll(wide, 1, 1) | np.roll(wide, -1, 1)
    return result


def _unsupported(grid: np.ndarray, cell: float) -> int:
    import numpy as np

    above = grid[:, :, 1:]
    held = above & _spread(grid[:, :, :-1])
    loose = np.flatnonzero((above & ~held).any(axis=(0, 1)))
    if len(loose) == 0:
        return 0
    above, held = above[:, :, loose], held[:, :, loose]
    # Pont : on rejoint un appui des deux côtés, sur le même axe, sans quitter la matière.
    steps = round(BRIDGE_MM / cell)
    bridged = np.zeros_like(held)
    for axis in (0, 1):
        reach = []
        for way in (1, -1):
            seen = held.copy()
            for _ in range(steps):
                grown = seen | (np.roll(seen, way, axis) & above)
                if (grown == seen).all():
                    break
                seen = grown
            reach.append(seen)
        bridged |= reach[0] & reach[1]
    near = held
    for _ in range(round(OVERHANG_MM / cell)):
        near = _spread(near) & above
    return int((above & ~bridged & ~near).sum())
