"""Remplissage d'un maillage par une grille de cellules, même s'il n'est pas fermé.

Utilisé par les contrôles (volume des pièces LDraw) et par le moteur (forme à
construire). Depuis chaque cellule, on compte les faces traversées le long des trois
axes : un nombre impair veut dire « à l'intérieur ». Les trois axes votent, ce qui
corrige les petits trous et les faces en double.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np

#: Couples (triangle, rayon) traités d'un coup, pour borner la mémoire.
_CHUNK = 4_000_000
#: Décalage des rayons (en cellules) : évite de passer pile sur une arête.
_JITTER = (1.234e-4, 2.718e-4)


def solid_grid(
    triangles: np.ndarray,
    origin: tuple[float, float, float],
    cell: tuple[float, float, float],
    shape: tuple[int, int, int],
) -> np.ndarray:
    """Cellules (booléens, ``shape``) dont le centre est dans le maillage.

    ``triangles`` : tableau n × 3 × 3. ``origin`` : coin de la grille.
    """
    import numpy as np

    votes = np.zeros(shape, dtype=np.uint8)
    if len(triangles) == 0 or 0 in shape:
        return votes.astype(bool)
    # Coordonnées en cellules : le centre de la cellule i est en i.
    points = (triangles - np.array(origin)) / np.array(cell) - 0.5
    for axis in range(3):
        votes += _parity(points, axis, shape)
    result: np.ndarray = votes >= 2
    return result


def _parity(points: np.ndarray, axis: int, shape: tuple[int, int, int]) -> np.ndarray:
    """Parité des faces traversées avant chaque cellule, le long d'un axe."""
    import numpy as np

    u, v = (a for a in range(3) if a != axis)
    size_u, size_v, depth = shape[u], shape[v], shape[axis]
    flat = points[:, :, [u, v]] - np.array(_JITTER)
    height = points[:, :, axis]
    lo = np.maximum(np.ceil(flat.min(axis=1)), 0).astype(np.int64)
    hi = np.minimum(np.floor(flat.max(axis=1)), [size_u - 1, size_v - 1]).astype(np.int64)
    a, b, c = flat[:, 0], flat[:, 1], flat[:, 2]
    area = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    wide = hi - lo + 1
    keep = np.flatnonzero((wide > 0).all(axis=1) & (np.abs(area) > 1e-12))
    # Une case de plus au bout : une face au-delà de la dernière cellule ne compte pas.
    flips = np.zeros((size_u, size_v, depth + 1), dtype=np.int32)
    if len(keep):
        counts = wide[keep, 0] * wide[keep, 1]
        total = np.cumsum(counts)
        cuts = np.searchsorted(total, np.arange(_CHUNK, total[-1] + _CHUNK, _CHUNK)) + 1
        for tri in np.split(keep, np.minimum(cuts, len(keep))):
            if len(tri) == 0:
                continue
            n = wide[tri, 0] * wide[tri, 1]
            t = np.repeat(tri, n)
            k = np.arange(len(t)) - np.repeat(np.cumsum(n) - n, n)
            iu = lo[t, 0] + k // wide[t, 1]
            iv = lo[t, 1] + k % wide[t, 1]
            # Coordonnées barycentriques du rayon dans le triangle.
            pu, pv = iu - a[t, 0], iv - a[t, 1]
            bu, bv = b[t, 0] - a[t, 0], b[t, 1] - a[t, 1]
            cu, cv = c[t, 0] - a[t, 0], c[t, 1] - a[t, 1]
            s = (pu * cv - pv * cu) / area[t]
            r = (bu * pv - bv * pu) / area[t]
            hit = (s >= 0) & (r >= 0) & (s + r <= 1)
            t, iu, iv, s, r = t[hit], iu[hit], iv[hit], s[hit], r[hit]
            z = height[t, 0] * (1 - s - r) + height[t, 1] * s + height[t, 2] * r
            iz = np.clip(np.ceil(z), 0, depth).astype(np.int64)
            np.add.at(flips, (iu, iv, iz), 1)
    inside = (np.cumsum(flips[:, :, :depth], axis=2) % 2).astype(np.uint8)
    result: np.ndarray = np.moveaxis(inside, 2, axis)
    return result
