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

from brick_factory.errors import NotFoundError
from brick_factory.parts.catalog import by_id, get
from brick_factory.parts.spec import Family, PartSpec
from brick_factory.sources.ldraw_geometry import LDrawFileNotFoundError, LDrawLibrary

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
    points = library.triangles(f"{ldraw_id}.dat").reshape(-1, 3)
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
        try:
            library.find(f"{text}.dat")
        except LDrawFileNotFoundError:
            pass
        else:
            name = library.title(text) or text
            return ResolvedPart(f"ldraw_{text}", text, name, _measured(library, text))
    close = difflib.get_close_matches(text, by_id(), n=3)
    hint = f" (proches : {', '.join(close)})" if close else ""
    if library is None:
        hint += " ; pour les autres pièces LDraw, installer la bibliothèque : bf setup ldraw"
    raise NotFoundError(f"pièce inconnue : {query}{hint}")


def placed_size(align: Alignment, rot: int) -> tuple[float, float]:
    """Emprise (X, Y) en tenons après rotation."""
    size = (align.studs_x, align.studs_y)
    return size if rot % 180 == 0 else (size[1], size[0])


#: Cosinus et sinus exacts des quarts de tour.
QUARTERS = ((1, 0), (0, 1), (-1, 0), (0, -1))


def ldraw_line(part: ResolvedPart, color: int, x: float, y: float, z: float, rot: int = 0) -> str:
    """Ligne LDraw de type 1 : la pièce posée en (x, y, z), tournée de ``rot`` degrés."""
    align = part.alignment
    width, depth = placed_size(align, rot)
    c, s = QUARTERS[rot // 90 % 4]
    origin_x = x + width / 2 + c * align.origin_x - s * align.origin_y
    origin_y = y + depth / 2 + s * align.origin_x + c * align.origin_y
    c, s = QUARTERS[(rot // 90 + align.quarter) % 4]
    position = (origin_x * STUD_LDU, -z * PLATE_LDU - align.bottom, origin_y * STUD_LDU)
    matrix = (c, 0, -s, 0, 1, 0, s, 0, c)
    numbers = " ".join(f"{v + 0.0:g}" for v in (*(round(p, 4) for p in position), *matrix))
    return f"1 {color} {numbers} {part.file_name}"
