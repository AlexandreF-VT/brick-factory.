"""Pièces déjà imprimées, comptées pendant que le moteur les pose."""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING

from brick_factory.engine.form import ANY, lab
from brick_factory.parts.catalog import catalog
from brick_factory.parts.colors import Color
from brick_factory.parts.spec import Family, PartSpec

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

#: Familles que le moteur sait poser tout seul.
USABLE = (Family.BRICK, Family.PLATE, Family.TILE, Family.SLOPE, Family.SLOPE_INVERTED)
#: Une autre teinte coûte autant que des tenons en moins (écart Lab de 100 = 5 tenons).
_SHADE_COST = 0.05


class Stock:
    """Nombre de pièces libres, par pièce et par rang de couleur."""

    def __init__(self, left: Counter[tuple[str, int]], colors: Sequence[Color]) -> None:
        self.left = left
        self.colors = colors
        self._near = _neighbours(colors)

    @classmethod
    def count(cls, pieces: Mapping[tuple[str, int], int], colors: Sequence[Color]) -> Stock:
        """``pieces`` : quantité par (numéro LDraw, code de couleur)."""
        rank = {color.code: n for n, color in enumerate(colors)}
        left = Counter(
            {
                (part, rank[code]): n
                for (part, code), n in pieces.items()
                if n > 0 and code in rank and part in usable()
            }
        )
        return cls(left, colors)

    def copy(self) -> Stock:
        same = Stock.__new__(Stock)
        same.left, same.colors, same._near = Counter(self.left), self.colors, self._near
        return same

    def move(self, spec: PartSpec, tint: int, count: int) -> None:
        self.left[str(spec.ldraw_id), tint] += count

    def pick(self, spec: PartSpec, tint: int) -> tuple[int, float] | None:
        """Couleur disponible la plus proche de ``tint``, et ce qu'elle coûte. ``None`` : rien."""
        part = str(spec.ldraw_id)
        if tint == ANY:  # pièce cachée : la couleur dont il reste le plus
            best = max(range(len(self.colors)), key=lambda n: self.left[part, n])
            return (best, 0.0) if self.left[part, best] > 0 else None
        for other, distance in self._near[tint]:
            if self.left[part, other] > 0:
                return other, distance * _SHADE_COST
        return None

    def cells(self) -> int:
        """Volume total, en cellules d'un tenon sur une plaque."""
        sizes = usable()
        return sum(sizes[part] * n for (part, _), n in self.left.items() if n > 0)


def usable() -> dict[str, int]:
    """Pièces que le moteur sait poser, et leur volume en cellules."""
    return {
        spec.ldraw_id: spec.studs_x * spec.studs_y * spec.plates
        for spec in catalog()
        if spec.family in USABLE and spec.ldraw_id is not None
    }


def _neighbours(colors: Sequence[Color]) -> list[list[tuple[int, float]]]:
    """Pour chaque couleur, toutes les autres de la plus proche à la plus lointaine."""
    import numpy as np

    if not colors:
        return []
    points = lab(np.array([c.rgb for c in colors], dtype=float))
    away = np.linalg.norm(points[:, None] - points[None], axis=2)
    return [[(int(n), float(row[n])) for n in np.argsort(row, kind="stable")] for row in away]
