"""Planche de pièces : toutes les pièces d'un set, posées à plat et rangées par couleur.

La plupart des sets n'ont pas de modèle 3D public. Leur inventaire, lui, est connu :
il suffit pour voir et fabriquer chaque pièce, le montage se faisant avec la notice
officielle. Une étape = une couleur, comme les plateaux d'impression.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from brick_factory.errors import NotFoundError
from brick_factory.parts.placement import STUD_LDU
from brick_factory.sources.inventory import InventoryRow, assembly, is_sticker, split_number
from brick_factory.sources.ldraw_geometry import LDrawLibrary
from brick_factory.sources.ldraw_model import ImportedModel, read_model

#: Couleur LDraw des pièces dont Rebrickable ne donne pas la couleur (gris clair).
_UNKNOWN_COLOR = 71
_GAP = STUD_LDU


@dataclass(frozen=True, slots=True)
class _Box:
    part: str
    color: int
    count: int
    left: float
    front: float
    bottom: float
    width: float
    depth: float


def lay_out(
    title: str,
    inventory: Iterable[InventoryRow],
    library: LDrawLibrary,
    colors: Mapping[int, int],
    alternates: Mapping[str, set[str]] | None = None,
) -> ImportedModel:
    """Pose les pièces de l'inventaire. Celles que LDraw n'a pas sont sautées et signalées.

    ``colors`` : numéro de couleur Rebrickable → code LDraw.
    """
    wanted: Counter[tuple[int, str]] = Counter()
    absent: Counter[str] = Counter()
    for row in inventory:
        if is_sticker(row):
            continue
        parts = _find(row.part.lower(), library, alternates or {})
        for part in parts:
            wanted[colors.get(row.color_id, _UNKNOWN_COLOR), part] += row.quantity
        if not parts:
            absent[row.part] += row.quantity
    boxes: dict[int, list[_Box]] = defaultdict(list)
    for (color, part), count in wanted.items():
        boxes[color].append(_box(part, color, count, library))
    if not boxes:
        raise NotFoundError("aucune pièce de cet inventaire n'est dans la bibliothèque LDraw")
    result = read_model(_ldraw(boxes), title, library)
    if absent:
        result.warnings.append(
            f"{absent.total()} pièce(s) absente(s) de la bibliothèque LDraw, non posée(s)"
        )
    return result


def _find(part: str, library: LDrawLibrary, alternates: Mapping[str, set[str]]) -> list[str]:
    """Fichiers LDraw d'une pièce officielle : la même, sinon la plus proche sans décor."""

    def known(number: str) -> bool:
        return library.has(f"{number}.dat")

    for candidate in (part, *sorted(alternates.get(part, ()))):
        if known(candidate):
            return [candidate]
    number = split_number(part)
    pieces = assembly(part)
    if pieces or number.assembly:  # un ensemble n'est pas sa seule pièce principale
        found = [next(filter(known, options), "") for options in pieces]
        return found if all(found) else []
    plain = part.replace(number.printed, "", 1) if number.printed else part
    molds = [plain, number.base, *(f"{number.base}{letter}" for letter in "abcde")]
    return [next(filter(known, molds))] if any(map(known, molds)) else []


def _box(part: str, color: int, count: int, library: LDrawLibrary) -> _Box:
    points = library.points(part)
    if not len(points):
        return _Box(part, color, count, 0, 0, 0, STUD_LDU, STUD_LDU)
    low, high = points.min(axis=0), points.max(axis=0)
    size = high - low
    return _Box(
        part, color, count, float(low[0]), float(low[2]), float(high[1]),
        _studs(size[0]), _studs(size[2]),
    )  # fmt: skip


def _studs(length: float) -> float:
    """Longueur arrondie au tenon supérieur : les pièces droites restent sur la grille."""
    return max(1, math.ceil(length / STUD_LDU - 0.01)) * STUD_LDU


def _ldraw(boxes: Mapping[int, list[_Box]]) -> str:
    """Range les pièces en lignes, une bande par couleur, la plus fournie d'abord."""

    def total(rows: list[_Box]) -> int:
        return sum(box.count for box in rows)

    every = [box for rows in boxes.values() for box in rows]
    area = sum(box.count * (box.width + _GAP) * (box.depth + _GAP) for box in every)
    limit = max(1.2 * math.sqrt(area), *(box.width for box in every))
    lines: list[str] = []
    z = 0.0
    for rows in sorted(boxes.values(), key=total, reverse=True):
        x = depth = 0.0
        for box in sorted(rows, key=lambda b: (-b.depth, -b.width, b.part)):
            for _ in range(box.count):
                if x and x + box.width > limit:
                    x, z, depth = 0.0, z + depth + _GAP, 0.0
                place = f"{x - box.left:.4f} {-box.bottom:.4f} {z - box.front:.4f}"
                lines.append(f"1 {box.color} {place} 1 0 0 0 1 0 0 0 1 {box.part}.dat")
                x += box.width + _GAP
                depth = max(depth, box.depth)
        z += depth + 3 * _GAP
        lines.append("0 STEP")
    return "\n".join(lines) + "\n"
