"""Stabilité : le modèle posé sur la table tient-il sous son propre poids ?

Même physique que StableLego et BrickGPT (équilibre des forces et des couples de
chaque pièce, retenue limitée de chaque tenon), réécrite pour un solveur libre :
HiGHS, fourni par SciPy, à la place de Gurobi. On cherche la répartition des efforts
qui tire le moins sur le tenon le plus chargé. S'il en faut plus que ce qu'un tenon
peut retenir, le modèle se déboîte.

Unités internes : retenue d'un tenon et tenon (8 mm). Des nombres proches de 1 sont
nécessaires : en grammes, le solveur échoue sur les grands modèles.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from brick_factory.checks.assembly import Assembly, Link, Piece
from brick_factory.checks.shapes import CELL
from brick_factory.parts.placement import STUD_LDU

if TYPE_CHECKING:
    import numpy as np

#: Retenue d'un tenon : 0,98 N, valeur mesurée sur de vraies LEGO et reprise par
#: BrickGPT (arXiv 2505.05469). À remplacer par nos mesures après la calibration (H2).
STUD_HOLD_G = 100.0
#: Bras de levier autour d'un tenon isolé, en tenons.
_ARM = 0.3
_TIME_LIMIT_S = 30.0
#: Coût d'un sol qui « retient » : choisi seulement si le modèle bascule.
_TIPPING_COST = 100.0


@dataclass
class Stability:
    status: str
    """``stable``, ``overloaded`` (se déboîte), ``tipping`` (bascule) ou ``unknown``."""
    load: float = 0.0
    """Effort du tenon le plus chargé, en part de ce qu'il retient (1 = limite)."""
    strained: list[tuple[int, int, float]] = field(default_factory=list)
    """Liaisons les plus chargées : pièces et effort, au-delà de la moitié de la retenue."""


def stability(assembly: Assembly, time_limit: float = _TIME_LIMIT_S) -> Stability:
    """Stabilité des groupes posés sur la table. Le pire groupe donne le résultat."""
    severity = ("stable", "unknown", "tipping", "overloaded")
    worst = Stability("stable")
    links: dict[int, list[Link]] = {}
    groups = assembly.groups()
    owner = {i: n for n, group in enumerate(groups) for i in group}
    for link in assembly.links:
        links.setdefault(owner[link.a], []).append(link)
    for number, group in enumerate(groups):
        grounded = [i for i in group if i in assembly.ground]
        if not grounded:
            continue
        found = _solve(assembly, group, grounded, links.get(number, []), time_limit)
        if severity.index(found.status) > severity.index(worst.status):
            worst.status = found.status
        worst.load = max(worst.load, found.load)
        worst.strained += found.strained
    worst.strained.sort(key=lambda s: -s[2])
    return worst


class _Columns:
    """Colonnes creuses : effet de chaque force inconnue sur l'équilibre des pièces."""

    def __init__(self, group: list[int], pieces: dict[int, Piece]) -> None:
        self.row = {index: n for n, index in enumerate(group)}
        self.centers = {index: pieces[index].center.tolist() for index in group}
        self.count = 0
        self.entries: tuple[list[int], list[int], list[float]] = ([], [], [])
        self.cost: list[float] = []
        self.free: list[bool] = []

    def add(
        self,
        point: np.ndarray,
        way: np.ndarray,
        on: Piece,
        by: Piece | None,
        cost: float,
        *,
        couple: bool = False,
        free: bool = False,
    ) -> int:
        """Force (ou couple) ``way`` au ``point`` sur ``on`` ; l'inverse sur ``by``."""
        rows, cols, values = self.entries
        px, py, pz = point.tolist()
        wx, wy, wz = way.tolist()
        for piece, sign in ((on, 1.0), (by, -1.0)):
            if piece is None:
                continue
            fx, fy, fz = sign * wx, sign * wy, sign * wz
            if couple:
                effect = (0.0, 0.0, 0.0, fx, fy, fz)
            else:
                cx, cy, cz = self.centers[piece.index]
                x, y, z = (px - cx) / STUD_LDU, (py - cy) / STUD_LDU, (pz - cz) / STUD_LDU
                effect = (fx, fy, fz, y * fz - z * fy, z * fx - x * fz, x * fy - y * fx)
            base = self.row[piece.index] * 6
            for k, value in enumerate(effect):
                if abs(value) > 1e-9:
                    rows.append(base + k)
                    cols.append(self.count)
                    values.append(value)
        self.cost.append(cost)
        self.free.append(free)
        self.count += 1
        return self.count - 1


def _solve(
    assembly: Assembly, group: list[int], grounded: list[int], links: list[Link], limit: float
) -> Stability:
    import numpy as np
    from scipy.optimize import linprog
    from scipy.sparse import coo_matrix, csr_matrix

    pieces = assembly.pieces
    columns = _Columns(group, pieces)
    # Avec des tenons tous verticaux, la pesanteur ne crée aucun effort horizontal.
    flat = all(link.points and abs(link.direction[2]) > 0.999 for link in links)
    pulls: list[tuple[list[int], int, int, float]] = []
    small = 1e-3
    for link in links:
        a, b = pieces[link.a], pieces[link.b]
        if not link.points:  # pin, axe, clip : tenu dans toutes les directions
            middle = (np.maximum(a.lower, b.lower) + np.minimum(a.upper, b.upper)) / 2
            for way in np.eye(3):
                columns.add(middle, way, b, a, 0.0, free=True)
                columns.add(middle, way, b, a, 0.0, couple=True, free=True)
            continue
        normal = np.array(link.direction)
        sides = _sides(normal)
        studs, spread = _anchors(np.array(link.points), sides)
        # Seuls les tenons des coins sont calculés ; ils portent la retenue de tous.
        hold = len(link.points) / len(studs)
        for base in studs:
            points = (
                [base]
                if spread
                else [base + STUD_LDU * _ARM * (i * sides[0] + j * sides[1]) for i, j in _CORNERS]
            )
            pulling = []
            for point in points:
                columns.add(point, normal, b, a, 0.0)
                pulling.append(columns.add(point, -normal, b, a, small))
            pulls.append((pulling, link.a, link.b, hold))
            if not flat:
                for way in sides:
                    columns.add(base, way, b, a, 0.0, free=True)
    up = np.array([0.0, 0.0, 1.0])
    holding = []
    for index in grounded:
        for point in _feet(pieces[index]):
            columns.add(point, up, pieces[index], None, 0.0)
            holding.append(columns.add(point, -up, pieces[index], None, _TIPPING_COST))
            if not flat:
                for way in np.eye(3)[:2]:
                    columns.add(point, way, pieces[index], None, 0.0, free=True)

    # Dernière inconnue : l'effort du tenon le plus chargé, qu'on rend minimal.
    size = columns.count + 1
    rows, cols, values = columns.entries
    equal = coo_matrix((values, (rows, cols)), shape=(len(group) * 6, size)).tocsr()
    weight = np.zeros(len(group) * 6)
    weight[2::6] = [pieces[i].shape.mass / STUD_HOLD_G for i in group]
    used = np.flatnonzero(np.diff(equal.indptr))
    upper_rows = [n for n, (pulling, *_) in enumerate(pulls) for _ in pulling]
    upper_cols = [c for pulling, *_ in pulls for c in pulling]
    upper = csr_matrix(
        (
            [1.0] * len(upper_cols) + [-hold for *_, hold in pulls],
            (upper_rows + list(range(len(pulls))), upper_cols + [size - 1] * len(pulls)),
        ),
        shape=(len(pulls), size),
    )
    bounds = [(None if free else 0, None) for free in columns.free] + [(0, None)]
    result = linprog(
        [*columns.cost, 1.0],
        A_ub=upper if pulls else None,
        b_ub=np.zeros(len(pulls)) if pulls else None,
        A_eq=equal[used],
        b_eq=weight[used],
        bounds=bounds,
        method="highs-ipm",
        options={"time_limit": limit},
    )
    if result.x is None or not result.success:
        return Stability("unknown")
    load = float(result.x[-1])
    strained: dict[tuple[int, int], float] = {}
    for pulling, a_index, b_index, hold in pulls:
        share = float(result.x[pulling].sum()) / hold
        if share > 0.5:
            key = (min(a_index, b_index), max(a_index, b_index))
            strained[key] = max(share, strained.get(key, 0.0))
    if load > 1:
        status = "overloaded"
    elif float(result.x[holding].sum()) > 1e-3 * weight.sum() + 1e-6:
        status = "tipping"
    else:
        status = "stable"
    return Stability(status, load, [(a, b, share) for (a, b), share in strained.items()])


_CORNERS = ((1, 1), (1, -1), (-1, 1), (-1, -1))


def _sides(normal: np.ndarray) -> np.ndarray:
    """Deux directions perpendiculaires à ``normal``."""
    import numpy as np

    helper = np.eye(3)[int(np.argmin(np.abs(normal)))]
    first = np.cross(normal, helper)
    first /= np.linalg.norm(first)
    return np.array([first, np.cross(normal, first)])


def _anchors(points: np.ndarray, sides: np.ndarray) -> tuple[np.ndarray, bool]:
    """Tenons extrêmes d'une liaison, et s'ils suffisent à tenir un couple (non alignés)."""
    import numpy as np

    across = points @ sides.T
    # Un peu de biais : sur une rangée, les quatre directions donnent bien les deux bouts.
    corners = np.array(_CORNERS) + np.array([0.01, 0.0])
    ends = {int(np.argmax(across @ corner)) for corner in corners}
    kept = points[sorted(ends)]
    if len(kept) < 3:
        return kept, False
    return kept, bool(np.linalg.matrix_rank(kept - kept[0], tol=1.0) >= 2)


def _feet(piece: Piece) -> np.ndarray:
    """Coins de la surface d'une pièce qui touche la table."""
    import numpy as np

    cells = np.argwhere(piece.shape.solid)
    points = piece.shape.origin + (cells + 0.5) * CELL
    points = points @ piece.matrix[:3, :3].T + piece.matrix[:3, 3]
    low = points[points[:, 2] < points[:, 2].min() + CELL]
    (x0, y0), (x1, y1) = low[:, :2].min(axis=0) - CELL / 2, low[:, :2].max(axis=0) + CELL / 2
    z = piece.lower[2]
    return np.array([(x, y, z) for x in (x0, x1) for y in (y0, y1)])
