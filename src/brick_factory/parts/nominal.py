"""Cotes nominales du système de briques (plan v3, section 6.1).

Ces valeurs sont les cotes *théoriques*, recoupées le 21/12/2026 entre six
sources publiées (voir ``docs/cotes-sources.md``). Les sources s'accordent sur
le pas, les hauteurs, le jeu et le diamètre des tenons ; elles divergent de
quelques dixièmes sur la hauteur de tenon, les parois et le tube inférieur.
Ces cotes de serrage seront de toute façon réglées par la calibration (M1),
contre de vraies LEGO. Les corrections propres à l'imprimante et au filament
vivent dans la géométrie de fabrication (:mod:`brick_factory.geometry`), jamais ici.

Toutes les longueurs sont en millimètres.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

#: Unité LDraw (LDU) en millimètres : 1 LDU = 0,4 mm, un pas = 20 LDU.
LDU_MM = 0.4


@dataclass(frozen=True, slots=True)
class NominalDimensions:
    """Cotes de référence du système, en mm."""

    pitch: float = 8.0
    """Entraxe des tenons."""
    gap_per_side: float = 0.1
    """Jeu entre pièces voisines, par côté."""
    brick_height: float = 9.6
    """Hauteur d'une brique, sans le tenon."""
    plate_height: float = 3.2
    """Hauteur d'une plaque (trois plaques = une brique)."""
    stud_diameter: float = 4.8
    stud_height: float = 1.7
    """Sources entre 1,6 et 1,8 mm ; valeur médiane retenue."""
    wall_thickness: float = 1.2
    """Paroi des pièces 2×N (sources : 1,2 à 1,6 ; 1,5 souvent cité pour les 1×N)."""
    top_thickness: float = 1.0
    """Épaisseur du dessus (sources : 1,0 à 1,6 mm), sans effet sur le serrage."""
    tube_outer_diameter: float = 6.51
    """Tube inférieur des pièces 2×N : serre entre trois ou quatre tenons."""
    tube_inner_diameter: float = 4.8
    pin_diameter: float = 3.2
    """Plot inférieur des pièces 1×N : serre entre deux tenons."""
    technic_hole_diameter: float = 4.8
    technic_hole_counterbore_diameter: float = 6.2
    """Lamage à l'entrée des trous Technic."""
    technic_hole_counterbore_depth: float = 0.9
    technic_hole_z: float = 5.8
    """Hauteur de l'axe des trous Technic au-dessus du bas de la brique."""
    axle_cross_width: float = 4.8
    axle_cross_arm: float = 1.8
    axle_end_gap: float = 0.2
    """Un axe de N tenons est plus court de ce jeu à chaque bout (LDraw, révision 2025-09)."""
    axle_bevel_length: float = 0.8
    """Longueur du biseau à chaque bout."""
    axle_bevel_depth: float = 0.3
    """Retrait du bout, par côté, au biseau."""
    bar_diameter: float = 3.2
    """Barres, clips et accessoires de minifig."""

    def outer_size(self, studs_x: int, studs_y: int) -> tuple[float, float]:
        """Encombrement extérieur (mm) d'une pièce de ``studs_x`` × ``studs_y`` tenons.

        >>> NOMINAL.outer_size(2, 4)
        (15.8, 31.8)
        """
        if studs_x < 1 or studs_y < 1:
            raise ValueError("une pièce a au moins 1 × 1 tenon")
        return (
            round(studs_x * self.pitch - 2 * self.gap_per_side, 4),
            round(studs_y * self.pitch - 2 * self.gap_per_side, 4),
        )

    def axle_length(self, studs: int) -> float:
        """Longueur réelle (mm) d'un axe dit « de ``studs`` tenons ».

        >>> NOMINAL.axle_length(3)
        23.6
        """
        return round(studs * self.pitch - 2 * self.axle_end_gap, 4)

    def height(self, plates: int) -> float:
        """Hauteur (mm, sans tenon) d'une pièce de ``plates`` hauteurs de plaque.

        >>> NOMINAL.height(3)  # une brique
        9.6
        """
        if plates < 1:
            raise ValueError("une pièce a au moins une hauteur de plaque")
        return round(plates * self.plate_height, 4)

    @property
    def tube_wall_contact_gap(self) -> float:
        """Jeu théorique entre le tube inférieur et un tenon voisin (mm).

        Le tube est au centre d'un carré de quatre tenons : la distance de son
        centre au centre d'un tenon est ``pitch × √2 / 2``. Une valeur proche de
        zéro (voire négative) signifie un serrage : c'est la cote critique que
        la calibration ajuste.
        """
        center_distance: float = self.pitch * 2**0.5 / 2
        return round(center_distance - self.stud_diameter / 2 - self.tube_outer_diameter / 2, 4)

    def as_dict(self) -> dict[str, float]:
        return asdict(self)


NOMINAL = NominalDimensions()
"""Instance par défaut, à utiliser partout dans le moteur."""


def mm_to_ldu(mm: float) -> float:
    """Convertit des millimètres en unités LDraw."""
    return mm / LDU_MM


def ldu_to_mm(ldu: float) -> float:
    """Convertit des unités LDraw en millimètres."""
    return ldu * LDU_MM
