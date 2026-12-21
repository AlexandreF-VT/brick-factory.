"""Description d'une pièce paramétrique (sans géométrie).

Une :class:`PartSpec` dit *quelle* pièce on veut (famille, taille en tenons,
hauteur en plaques, options). La géométrie est construite par
:mod:`brick_factory.parts.cad` à partir de cette description, des cotes
nominales et des paramètres de fabrication.

Repère : X = largeur (``studs_x``), Y = longueur ou profondeur (``studs_y``),
Z vers le haut ; origine au centre du dessous de la pièce. Pour une pente, la
face inclinée descend vers −Y (l'avant) ; les tenons restent à l'arrière.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class Family(StrEnum):
    BRICK = "brick"
    PLATE = "plate"
    TILE = "tile"
    ROUND_BRICK = "round_brick"
    ROUND_PLATE = "round_plate"
    ROUND_TILE = "round_tile"
    SLOPE = "slope"
    SLOPE_INVERTED = "slope_inverted"
    CURVED_SLOPE = "curved_slope"
    ARCH = "arch"
    TECHNIC_BRICK = "technic_brick"
    TECHNIC_AXLE = "technic_axle"
    TECHNIC_PIN = "technic_pin"
    SNOT_BRICK = "snot_brick"
    CLIP_PLATE = "clip_plate"
    BAR_PLATE = "bar_plate"


#: Vague d'introduction de chaque famille (plan v3, section 6.2).
FAMILY_WAVE: dict[Family, int] = {
    Family.BRICK: 1,
    Family.PLATE: 1,
    Family.TILE: 1,
    Family.ROUND_BRICK: 1,
    Family.ROUND_PLATE: 1,
    Family.ROUND_TILE: 1,
    Family.SLOPE: 2,
    Family.SLOPE_INVERTED: 2,
    Family.CURVED_SLOPE: 2,
    Family.ARCH: 2,
    Family.SNOT_BRICK: 2,
    Family.CLIP_PLATE: 2,
    Family.BAR_PLATE: 2,
    Family.TECHNIC_BRICK: 3,
    Family.TECHNIC_AXLE: 3,
    Family.TECHNIC_PIN: 3,
}

_FAMILY_LABEL: dict[Family, str] = {
    Family.BRICK: "Brique",
    Family.PLATE: "Plaque",
    Family.TILE: "Tuile",
    Family.ROUND_BRICK: "Brique ronde",
    Family.ROUND_PLATE: "Plaque ronde",
    Family.ROUND_TILE: "Tuile ronde",
    Family.SLOPE: "Pente",
    Family.SLOPE_INVERTED: "Pente inversée",
    Family.CURVED_SLOPE: "Pente courbe",
    Family.ARCH: "Arche",
    Family.TECHNIC_BRICK: "Brique Technic",
    Family.TECHNIC_AXLE: "Axe Technic",
    Family.TECHNIC_PIN: "Pin Technic",
    Family.SNOT_BRICK: "Brique à tenon latéral",
    Family.CLIP_PLATE: "Plaque à clip",
    Family.BAR_PLATE: "Plaque à barre",
}


@dataclass(frozen=True, slots=True)
class PartSpec:
    """Une pièce paramétrique.

    ``plates`` : hauteur en hauteurs de plaque (3 = une brique).
    ``slope_rows`` : pour les pentes, nombre de rangées occupées par la face
    inclinée (les autres portent des tenons).
    ``studs`` : ``False`` pour une pièce lisse (tuile, éprouvette de tube).
    ``open_bottom`` : ``False`` pour un dessous plein (éprouvette de tenons).
    """

    family: Family
    studs_x: int = 1
    studs_y: int = 1
    plates: int = 3
    slope_rows: int = 0
    studs: bool = True
    open_bottom: bool = True
    ldraw_id: str | None = None
    name: str = ""
    tags: tuple[str, ...] = field(default=())

    def __post_init__(self) -> None:
        if self.studs_x < 1 or self.studs_y < 1:
            raise ValueError("une pièce a au moins 1 × 1 tenon")
        if self.plates < 1:
            raise ValueError("une pièce a au moins une hauteur de plaque")
        if self.family in (Family.SLOPE, Family.SLOPE_INVERTED) and not (
            1 <= self.slope_rows < self.studs_y
        ):
            raise ValueError("une pente garde au moins une rangée de tenons")
        if self.family is Family.ARCH and (self.studs_x != 1 or self.studs_y < 3):
            raise ValueError("une arche fait 1 × 3 tenons ou plus")

    @property
    def wave(self) -> int:
        return FAMILY_WAVE[self.family]

    @property
    def part_id(self) -> str:
        """Identifiant interne stable, ex. ``brick_2x4``, ``slope45_2x2``, ``plate_1x2_tall``."""
        if self.family is Family.TECHNIC_AXLE:
            return f"technic_axle_{self.studs_y}"
        if self.family is Family.TECHNIC_PIN:
            return "technic_pin"
        size = f"{self.studs_x}x{self.studs_y}"
        if self.family is Family.CURVED_SLOPE:
            suffix = "" if self.plates == 2 else f"x{self.plates}p"
            return f"curved_slope_{self.studs_y}x{self.studs_x}{suffix}"
        if self.family in (Family.SLOPE, Family.SLOPE_INVERTED):
            angle = self.slope_angle_label
            prefix = "slope" if self.family is Family.SLOPE else "slope_inv"
            size = f"{self.studs_y}x{self.studs_x}"  # usage LEGO : profondeur × largeur
            return f"{prefix}{angle}_{size}"
        default_plates = 1 if self.family in _PLATE_LIKE else 3
        suffix = "" if self.plates == default_plates else f"x{self.plates}p"
        return f"{self.family.value}_{size}{suffix}"

    @property
    def slope_angle_label(self) -> str:
        """Angle usuel d'une pente : 45 pour une rangée inclinée, 33 pour deux…"""
        return {1: "45", 2: "33", 3: "18"}.get(self.slope_rows, f"r{self.slope_rows}")

    @property
    def display_name(self) -> str:
        if self.name:
            return self.name
        label = _FAMILY_LABEL[self.family]
        if self.family is Family.TECHNIC_AXLE:
            return f"{label} {self.studs_y}"
        if self.family is Family.TECHNIC_PIN:
            return label
        if self.family in (Family.SLOPE, Family.SLOPE_INVERTED):
            return f"{label} {self.slope_angle_label}° {self.studs_y}×{self.studs_x}"
        if self.family is Family.CURVED_SLOPE:
            return f"{label} {self.studs_y}×{self.studs_x}"
        if self.family is Family.ARCH and self.plates != 3:
            return f"{label} {self.studs_x}×{self.studs_y}×{self.plates // 3}"
        return f"{label} {self.studs_x}×{self.studs_y}"


_PLATE_LIKE = frozenset(
    {
        Family.PLATE,
        Family.TILE,
        Family.ROUND_PLATE,
        Family.ROUND_TILE,
        Family.CLIP_PLATE,
        Family.BAR_PLATE,
    }
)
