"""Où poser une pièce : repère du modèle (tenons, plaques) → repère LDraw.

Repère du modèle : X vers la droite et Y vers le fond, en tenons ; Z vers le
haut, en hauteurs de plaque. Une pièce est posée par le **coin** (X, Y minimum)
de son emprise après rotation, et par son dessous.

Chaque pièce LDraw a sa propre origine et sa propre orientation. Pour les
pièces du catalogue, elles suivent les règles de :func:`alignment`, vérifiées
sur les 106 pièces : la position enregistrée ne dépend donc pas de la présence
de la bibliothèque LDraw. Les autres pièces sont mesurées dans la bibliothèque.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from typing import Literal

from brick_factory.errors import NotFoundError
from brick_factory.parts.catalog import by_id, get
from brick_factory.parts.spec import Family, PartSpec
from brick_factory.sources.ldraw_geometry import LDrawLibrary

STUD_LDU = 20.0
PLATE_LDU = 8.0
#: Hauteur de l'axe d'un axe ou d'un pin couché : dans les trous Technic quand z = 1.
AXLE_CENTER_LDU = 6.0


@dataclass(frozen=True, slots=True)
class Alignment:
    """Passage du repère LDraw de la pièce à son emprise dans le modèle."""

    studs_x: float
    studs_y: float
    quarter: int = 0
    """Quarts de tour (sens direct vu de dessus) à appliquer à la pièce LDraw."""
    origin_x: float = 0.0
    origin_y: float = 0.0
    """Origine LDraw par rapport au centre de l'emprise, en tenons."""
    bottom: float = 0.0
    """Ordonnée Y LDraw du dessous de la pièce, en LDU."""


@dataclass(frozen=True, slots=True)
class ResolvedPart:
    """Pièce trouvée au catalogue ou dans la bibliothèque LDraw."""

    part_id: str
    ldraw_id: str
    name: str
    alignment: Alignment
    spec: PartSpec | None = None

    @property
    def file_name(self) -> str:
        return f"{self.ldraw_id}.dat"


def alignment(spec: PartSpec) -> Alignment:
    """Origine et orientation LDraw d'une pièce du catalogue."""
    x, y, bottom = spec.studs_x, spec.studs_y, spec.plates * PLATE_LDU
    if spec.family in (Family.TECHNIC_AXLE, Family.TECHNIC_PIN):
        return Alignment(1, y, quarter=1, bottom=AXLE_CENTER_LDU)
    if spec.family in (Family.SLOPE, Family.SLOPE_INVERTED):
        # Origine au centre de la rangée de tenons du fond.
        return Alignment(x, y, origin_y=y / 2 - 0.5, bottom=bottom)
    if spec.family is Family.CURVED_SLOPE:
        return Alignment(x, y, bottom=0.0)
    if spec.family is Family.CLIP_PLATE:
        return Alignment(x, y, quarter=2, bottom=bottom)
    # LDraw couche la grande dimension sur X ; notre catalogue, sur Y.
    return Alignment(x, y, quarter=0 if x == y else 1, bottom=bottom)


def _measured(library: LDrawLibrary, ldraw_id: str) -> Alignment:
    points = library.points(ldraw_id)
    if points.size == 0:
        raise NotFoundError(f"pièce LDraw sans géométrie : {ldraw_id}")
    lo, hi = points.min(axis=0), points.max(axis=0)
    studs_x = max(1, round(float(hi[0] - lo[0]) / STUD_LDU))
    studs_y = max(1, round(float(hi[2] - lo[2]) / STUD_LDU))
    return Alignment(
        studs_x,
        studs_y,
        origin_x=-float(lo[0] + hi[0]) / 2 / STUD_LDU,
        origin_y=-float(lo[2] + hi[2]) / 2 / STUD_LDU,
        bottom=float(hi[1]),
    )


_SIZE = re.compile(r"(\d+)x(\d+)")


def resolve_part(query: str, library: LDrawLibrary | None = None) -> ResolvedPart:
    """Pièce à partir d'un identifiant (``brick_2x4``, ``brick_4x2``) ou d'un numéro LDraw."""
    text = query.strip().lower().replace("×", "x").replace(" ", "_").removesuffix(".dat")
    spec: PartSpec | None = None
    for candidate in (text, _SIZE.sub(r"\2x\1", text, count=1)):
        try:
            spec = get(candidate)
            break
        except KeyError:
            continue
    if spec is not None and spec.ldraw_id is not None:
        return ResolvedPart(spec.part_id, spec.ldraw_id, spec.display_name, alignment(spec), spec)
    if library is not None and text:
        # Le nom d'une pièce embarquée dans un set contient des espaces : l'essayer tel quel.
        for name in (query.strip().lower().removesuffix(".dat"), text):
            if library.has(f"{name}.dat"):
                return library_part(name, library)
    close = difflib.get_close_matches(text, by_id(), n=3)
    hint = f" (proches : {', '.join(close)})" if close else ""
    if library is None:
        hint += " ; pour les autres pièces LDraw, installer la bibliothèque : uv run bf setup ldraw"
    raise NotFoundError(f"pièce inconnue : {query}{hint}")


def library_part(ldraw_id: str, library: LDrawLibrary) -> ResolvedPart:
    """Pièce mesurée dans la bibliothèque LDraw."""
    title = library.title(ldraw_id) or ldraw_id
    return ResolvedPart(f"ldraw_{ldraw_id}", ldraw_id, title, _measured(library, ldraw_id))


def placed_size(align: Alignment, rot: int) -> tuple[float, float]:
    """Emprise (X, Y) en tenons après rotation."""
    size = (align.studs_x, align.studs_y)
    return size if rot % 180 == 0 else (size[1], size[0])


#: Cosinus et sinus exacts des quarts de tour.
QUARTERS = ((1, 0), (0, 1), (-1, 0), (0, -1))


def ldraw_line(part: ResolvedPart, color: int, x: float, y: float, z: float, rot: int = 0) -> str:
    """Ligne LDraw de type 1 : la pièce posée en (x, y, z), tournée de ``rot`` degrés."""
    return transform_line(part.file_name, color, grid_transform(part, x, y, z, rot))


#: Position (3 nombres) puis matrice (9 nombres, par lignes), comme dans un fichier LDraw.
Transform = tuple[
    float, float, float, float, float, float, float, float, float, float, float, float
]
Quarter = Literal[0, 90, 180, 270]
_ROTATIONS: tuple[Quarter, ...] = (0, 90, 180, 270)
#: Écart admis (LDU, soit 0,001 mm) pour dire qu'une pièce importée est sur la grille.
GRID_TOLERANCE = 0.0025


def grid_transform(part: ResolvedPart, x: float, y: float, z: float, rot: int = 0) -> Transform:
    """Position et matrice LDraw d'une pièce posée sur la grille."""
    align = part.alignment
    width, depth = placed_size(align, rot)
    c, s = QUARTERS[rot // 90 % 4]
    origin_x = x + width / 2 + c * align.origin_x - s * align.origin_y
    origin_y = y + depth / 2 + s * align.origin_x + c * align.origin_y
    c, s = QUARTERS[(rot // 90 + align.quarter) % 4]
    position = (origin_x * STUD_LDU, -z * PLATE_LDU - align.bottom, origin_y * STUD_LDU)
    return (*position, c, 0, -s, 0, 1, 0, s, 0, c)


def transform_line(file_name: str, color: int, transform: Transform) -> str:
    """Ligne LDraw de type 1 pour une position et une orientation quelconques."""
    position = (round(v, 4) for v in transform[:3])
    matrix = (round(v, 6) for v in transform[3:])
    numbers = " ".join(f"{v + 0.0:.10g}" for v in (*position, *matrix))
    return f"1 {color} {numbers} {file_name}"


def on_grid(align: Alignment, transform: Transform) -> tuple[float, float, float, Quarter] | None:
    """Inverse de :func:`ldraw_line` : (x, y, z, rot), ou ``None`` si la pièce est inclinée."""
    for rot in _ROTATIONS:
        c, s = QUARTERS[(rot // 90 + align.quarter) % 4]
        matrix = (c, 0, -s, 0, 1, 0, s, 0, c)
        if any(abs(a - b) > 1e-6 for a, b in zip(transform[3:], matrix, strict=True)):
            continue
        width, depth = placed_size(align, rot)
        c, s = QUARTERS[rot // 90]
        x = transform[0] / STUD_LDU - width / 2 - (c * align.origin_x - s * align.origin_y)
        y = transform[2] / STUD_LDU - depth / 2 - (s * align.origin_x + c * align.origin_y)
        z = -(transform[1] + align.bottom) / PLATE_LDU
        return round(x, 4) + 0.0, round(y, 4) + 0.0, round(z, 4) + 0.0, rot
    return None


def bounds(
    library: LDrawLibrary, ldraw_id: str, transform: Transform
) -> tuple[float, float, float, tuple[float, float]]:
    """Coin (x, y, z) et emprise, en tenons et plaques, de l'encombrement d'une pièce posée."""
    import numpy as np

    points = library.points(ldraw_id)
    matrix = np.array(transform[3:], dtype=float).reshape(3, 3)
    placed = points @ matrix.T + np.array(transform[:3], dtype=float)
    lo, hi = placed.min(axis=0), placed.max(axis=0)
    size = (round(float(hi[0] - lo[0]) / STUD_LDU, 2), round(float(hi[2] - lo[2]) / STUD_LDU, 2))
    x, y, z = float(lo[0]) / STUD_LDU, float(lo[2]) / STUD_LDU, -float(hi[1]) / PLATE_LDU
    return round(x, 2) + 0.0, round(y, 2) + 0.0, round(z, 2) + 0.0, size
