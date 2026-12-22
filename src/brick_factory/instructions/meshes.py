"""Dessin d'une pièce pour la notice : triangles colorés, normales lissées et arêtes.

Contrairement à ``sources/ldraw_geometry.py`` (volumes et cotes), on garde ici ce qui
sert à l'image : couleurs imprimées, arêtes (type 2) et contours conditionnels (type 5).
Repère redressé (X, Z, −Y), en LDU, Z vers le haut, comme ``checks/shapes.py``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from brick_factory.sources.ldraw_geometry import LDrawFileNotFoundError, LDrawLibrary

if TYPE_CHECKING:
    import numpy as np

#: Code LDraw « couleur de la pièce ».
INHERIT = 16
_MAX_DEPTH = 32
#: Deux facettes à moins de cet angle forment une surface courbe (cylindre à 16 pans : 22,5°).
_SMOOTH_COS = 0.85


@dataclass(frozen=True, eq=False)
class PartMesh:
    triangles: np.ndarray
    """n × 3 × 3."""
    colors: np.ndarray
    """Code couleur de chaque triangle (``INHERIT`` : celle de la pièce)."""
    normals: np.ndarray
    """n × 3 × 3 : normale lissée à chaque sommet, de signe quelconque."""
    edges: np.ndarray
    """m × 2 × 3."""
    outlines: np.ndarray
    """k × 4 × 3 : segment, puis ses deux points de contrôle."""

    @property
    def points(self) -> np.ndarray:
        result: np.ndarray = self.triangles.reshape(-1, 3)
        return result


@dataclass(frozen=True, eq=False)
class _Raw:
    triangles: np.ndarray
    colors: np.ndarray
    edges: np.ndarray
    outlines: np.ndarray


class MeshReader:
    """Lit et garde en mémoire les pièces d'une bibliothèque."""

    def __init__(self, library: LDrawLibrary) -> None:
        self.library = library
        self._raw: dict[str, _Raw] = {}
        self._parts: dict[str, PartMesh | None] = {}

    def part(self, ldraw_id: str) -> PartMesh | None:
        """Dessin d'une pièce, ou ``None`` si la bibliothèque ne la connaît pas."""
        import numpy as np

        if ldraw_id not in self._parts:
            try:
                raw = self._read(f"{ldraw_id}.dat", 0)
            except LDrawFileNotFoundError:
                raw = None
            if raw is None or len(raw.triangles) == 0:
                self._parts[ldraw_id] = None
            else:
                turn = np.array([[1.0, 0, 0], [0, 0, 1], [0, -1, 0]])
                triangles = raw.triangles @ turn.T
                self._parts[ldraw_id] = PartMesh(
                    triangles,
                    raw.colors,
                    smooth_normals(triangles),
                    raw.edges @ turn.T,
                    raw.outlines @ turn.T,
                )
        return self._parts[ldraw_id]

    def _read(self, name: str, depth: int) -> _Raw:
        import numpy as np

        key = name.strip().replace("\\", "/").lower()
        if key in self._raw:
            return self._raw[key]
        if depth > _MAX_DEPTH:
            raise RecursionError(f"références LDraw trop profondes : {name}")
        triangles: list[list[float]] = []
        colors: list[int] = []
        edges: list[list[float]] = []
        outlines: list[list[float]] = []
        parts: list[_Raw] = []
        for line in self.library.text(name).splitlines():
            fields = line.split(maxsplit=14)
            if len(fields) < 8 or fields[0] not in "12345":
                continue
            kind = fields[0]
            try:
                color = int(fields[1], 0)
                numbers = [float(v) for v in fields[2:14]]
            except ValueError:
                continue
            if kind == "1" and len(fields) == 15:
                try:
                    child = self._read(fields[14], depth + 1)
                except LDrawFileNotFoundError:
                    continue
                parts.append(_moved(child, numbers, color))
            elif kind == "2":
                edges.append(numbers[:6])
            elif kind == "3" and len(numbers) >= 9:
                triangles.append(numbers[:9])
                colors.append(color)
            elif kind == "4" and len(numbers) == 12:
                triangles += [numbers[:9], numbers[:3] + numbers[6:]]
                colors += [color, color]
            elif kind == "5" and len(numbers) == 12:
                outlines.append(numbers)
        parts.append(
            _Raw(
                np.array(triangles, float).reshape(-1, 3, 3),
                np.array(colors, dtype=np.int64),
                np.array(edges, float).reshape(-1, 2, 3),
                np.array(outlines, float).reshape(-1, 4, 3),
            )
        )
        result = _Raw(
            np.concatenate([p.triangles for p in parts]),
            np.concatenate([p.colors for p in parts]),
            np.concatenate([p.edges for p in parts]),
            np.concatenate([p.outlines for p in parts]),
        )
        self._raw[key] = result
        return result


def _moved(raw: _Raw, numbers: list[float], color: int) -> _Raw:
    import numpy as np

    shift = np.array(numbers[:3])
    turn = np.array(numbers[3:]).reshape(3, 3).T
    return _Raw(
        raw.triangles @ turn + shift,
        np.where(raw.colors == INHERIT, color, raw.colors),
        raw.edges @ turn + shift,
        raw.outlines @ turn + shift,
    )


def smooth_normals(triangles: np.ndarray) -> np.ndarray:
    """Normale à chaque sommet : moyenne des facettes voisines presque parallèles.

    Le sens des facettes LDraw n'est pas fiable : on compare les directions, pas les signes.
    """
    import numpy as np

    flat = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    length = np.linalg.norm(flat, axis=1, keepdims=True)
    unit = flat / np.where(length > 1e-9, length, 1.0)
    corners = np.round(triangles.reshape(-1, 3), 2)
    _, vertex = np.unique(corners, axis=0, return_inverse=True)
    vertex = vertex.reshape(-1)
    face = np.repeat(np.arange(len(triangles)), 3)
    order = np.argsort(vertex, kind="stable")
    starts = np.flatnonzero(np.r_[True, np.diff(vertex[order]) > 0])
    counts = np.diff(np.r_[starts, len(order)])
    # Toutes les paires (coin, coin) d'un même sommet.
    size = np.repeat(counts, counts)
    first = np.repeat(order, size)
    begin = np.repeat(np.repeat(starts, counts), size)
    offset = np.arange(size.sum()) - np.repeat(np.r_[0, np.cumsum(size)[:-1]], size)
    second = order[begin + offset]
    dots = np.einsum("ij,ij->i", unit[face[first]], unit[face[second]])
    close = np.abs(dots) > _SMOOTH_COS
    first, second, dots = first[close], second[close], dots[close]
    parts = flat[face[second]] * np.sign(dots)[:, None]
    total = np.stack([np.bincount(first, parts[:, a], len(corners)) for a in range(3)], axis=1)
    norm = np.linalg.norm(total, axis=1, keepdims=True)
    result = np.where(norm > 1e-9, total / np.where(norm > 1e-9, norm, 1.0), unit[face])
    return result.reshape(-1, 3, 3)
