"""Éprouvettes de calibration M1 à M4 (plan v3, sections 11 et 13).

Chaque éprouvette fait varier **une seule** cote de serrage autour de la valeur
nominale ; toutes les autres restent au réglage de base. Elle porte un code
gravé (``S3``, ``T7``…) que l'on retrouve dans le manifeste et la fiche de
mesures.

- **M1** — tenons, tubes, plots, nervures (grille −0,10 à +0,10 mm, pas
  0,025) ; deux orientations d'impression (tenons en haut / en bas).
- **M2** — Technic : trous ronds, axes, trous en croix, pins.
- **M3** — spéciales : barres, clips, longues plaques (retrait), formes de la
  vague 2 (tuile, pentes, SNOT, ronde) au réglage de base.
- **M4** — répétabilité : vingt pièces identiques au réglage retenu, sans variable.

Démarche en entonnoir : une grille large d'abord, puis une grille fine
autour du meilleur résultat (``center`` / ``step`` / ``count``).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from brick_factory.geometry.fabrication import OFFSET_DESCRIPTIONS, FabricationParams
from brick_factory.parts.nominal import NOMINAL
from brick_factory.parts.spec import Family, PartSpec

F = Family

LABEL_DEPTH = 0.4
"""Profondeur de gravure des codes (mm)."""
AXLE_HOLE_BLOCK_HEIGHT = 6.0


class Orientation(StrEnum):
    UP = "up"
    """Tenons en haut (orientation normale)."""
    DOWN = "down"
    """Tenons en bas : pièce retournée, supports nécessaires sous les tenons."""


class LabelFace(StrEnum):
    FRONT = "front"
    BACK = "back"
    TOP = "top"


@dataclass(frozen=True)
class Coupon:
    """Une éprouvette : une pièce, un décalage, un code."""

    code: str
    model: str
    variable: str
    """Décalage étudié (clé de :class:`~brick_factory.geometry.fabrication.Offsets`) ou
    ``shape`` / ``shrink`` pour les pièces de contrôle sans variable."""
    offset: float
    kind: str
    """Type de construction : ``part``, ``axle_tag``, ``axle_hole_block``, ``pin``."""
    spec: PartSpec
    test: str
    """Comment l'essayer (affiché dans la fiche de mesures)."""
    orientation: Orientation = Orientation.UP
    label_face: LabelFace = LabelFace.FRONT
    label_size: float = 3.0
    index: int = 0

    def fabrication(self, base: FabricationParams) -> FabricationParams:
        if self.variable in OFFSET_DESCRIPTIONS:
            return base.with_offsets(**{self.variable: self.offset})
        return base

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "model": self.model,
            "variable": self.variable,
            "offset_mm": self.offset,
            "part": self.spec.part_id,
            "orientation": self.orientation.value,
            "test": self.test,
        }


def offset_grid(center: float = 0.0, step: float = 0.025, count: int = 9) -> list[float]:
    """Grille de ``count`` décalages centrée sur ``center`` (mm, arrondis au µm).

    >>> offset_grid()
    [-0.1, -0.075, -0.05, -0.025, 0.0, 0.025, 0.05, 0.075, 0.1]
    """
    if count < 1:
        raise ValueError("au moins une valeur")
    half = (count - 1) / 2
    return [round(center + (i - half) * step, 3) for i in range(count)]


@dataclass
class GridSettings:
    """Réglage des grilles : pas, nombre de valeurs, centre par variable."""

    step: float | None = None
    count: int | None = None
    centers: Mapping[str, float] = field(default_factory=dict)

    def grid(self, variable: str, step: float, count: int) -> list[float]:
        return offset_grid(
            self.centers.get(variable, 0.0),
            self.step if self.step is not None else step,
            self.count if self.count is not None else count,
        )


def _series(
    model: str,
    letter: str,
    variable: str,
    values: list[float],
    make: Callable[[int], tuple[str, PartSpec]],
    test: str,
    orientation: Orientation = Orientation.UP,
    **extra: Any,
) -> list[Coupon]:
    suffix = "b" if orientation is Orientation.DOWN else ""
    coupons = []
    for i, value in enumerate(values, start=1):
        kind, spec = make(i)
        coupons.append(
            Coupon(
                code=f"{letter}{i}{suffix}",
                model=model,
                variable=variable,
                offset=value,
                kind=kind,
                spec=spec,
                test=test,
                orientation=orientation,
                index=i,
                **extra,
            )
        )
    return coupons


def m1_coupons(
    grid: GridSettings | None = None,
    orientations: tuple[Orientation, ...] = (Orientation.UP, Orientation.DOWN),
) -> list[Coupon]:
    """M1 : tenons (S), tubes (T), plots (P), nervures (R) ; ~30 éprouvettes par orientation."""
    g = grid or GridSettings()
    stud_coupon = PartSpec(F.BRICK, 2, 2, open_bottom=False)
    tube_coupon = PartSpec(F.BRICK, 2, 2, studs=False)
    pin_coupon = PartSpec(F.BRICK, 1, 4, studs=False)
    coupons: list[Coupon] = []
    for orientation in orientations:
        coupons += _series(
            "M1",
            "S",
            "stud",
            g.grid("stud", 0.025, 9),
            lambda _i: ("part", stud_coupon),
            "Emboîter une vraie brique ou plaque 2×2 LEGO sur les tenons.",
            orientation,
        )
        coupons += _series(
            "M1",
            "T",
            "tube",
            g.grid("tube", 0.025, 9),
            lambda _i: ("part", tube_coupon),
            "Emboîter l'éprouvette sur une vraie plaque 2×2 LEGO (tube central).",
            orientation,
        )
        coupons += _series(
            "M1",
            "P",
            "pin",
            g.grid("pin", 0.025, 9),
            lambda _i: ("part", pin_coupon),
            "Emboîter l'éprouvette sur une vraie plaque 1×4 LEGO (plots).",
            orientation,
        )
        coupons += _series(
            "M1",
            "R",
            "rib",
            g.grid("rib", 0.1, 3),
            lambda _i: ("part", tube_coupon),
            "Emboîter sur une vraie plaque 2×2 LEGO (nervures contre les tenons).",
            orientation,
        )
    return coupons


def m2_coupons(grid: GridSettings | None = None) -> list[Coupon]:
    """M2 : trous Technic (H), axes (A), trous en croix (X), pins (N) ; ~32 éprouvettes."""
    g = grid or GridSettings()
    coupons: list[Coupon] = []
    coupons += _series(
        "M2",
        "H",
        "technic_hole",
        g.grid("technic_hole", 0.025, 9),
        lambda _i: ("part", PartSpec(F.TECHNIC_BRICK, 1, 4)),
        "Y passer une vraie pin LEGO (friction et sans friction) et un vrai axe.",
    )
    coupons += _series(
        "M2",
        "A",
        "axle",
        g.grid("axle", 0.025, 9),
        lambda _i: ("axle_tag", PartSpec(F.TECHNIC_AXLE, 1, 4)),
        "Glisser l'axe dans une vraie roue ou un vrai connecteur LEGO à trou en croix.",
        label_face=LabelFace.TOP,
    )
    coupons += _series(
        "M2",
        "X",
        "axle_hole",
        g.grid("axle_hole", 0.025, 9),
        lambda _i: ("axle_hole_block", PartSpec(F.BRICK, 1, 3, studs=False, open_bottom=False)),
        "Y glisser un vrai axe LEGO : doit tenir sans forcer ni tomber.",
    )
    coupons += _series(
        "M2",
        "N",
        "technic_pin",
        g.grid("technic_pin", 0.05, 5),
        lambda _i: ("pin", PartSpec(F.TECHNIC_PIN, 1, 2)),
        "Assembler deux vraies poutres LEGO avec la pin. Repère : nombre d'encoches du collet.",
    )
    return coupons


def m3_coupons(grid: GridSettings | None = None) -> list[Coupon]:
    """M3 : barres (B), clips (C), longues plaques (L), formes de la vague 2 (G)."""
    g = grid or GridSettings()
    coupons: list[Coupon] = []
    coupons += _series(
        "M3",
        "B",
        "bar",
        g.grid("bar", 0.05, 5),
        lambda _i: ("part", PartSpec(F.BAR_PLATE, 1, 2, plates=1)),
        "Clipper la barre dans un vrai clip LEGO.",
        label_size=2.2,
    )
    coupons += _series(
        "M3",
        "C",
        "clip",
        g.grid("clip", 0.05, 5),
        lambda _i: ("part", PartSpec(F.CLIP_PLATE, 1, 1, plates=1)),
        "Clipper une vraie barre LEGO (ou un accessoire de minifig) dans le clip.",
        label_face=LabelFace.FRONT,
        label_size=2.2,
    )
    long_plates = [(2, 16), (6, 16), (16, 16)]
    coupons += _series(
        "M3",
        "L",
        "shrink",
        [0.0] * len(long_plates),
        lambda i: ("part", PartSpec(F.PLATE, *long_plates[i - 1], plates=1)),
        "Mesurer longueur et largeur (3 fois) ; emboîter de vraies plaques aux deux bouts.",
        label_size=2.2,
    )
    shapes = [
        PartSpec(F.TILE, 2, 2, plates=1, studs=False),
        PartSpec(F.SLOPE, 2, 2, slope_rows=1),
        PartSpec(F.SLOPE, 2, 3, slope_rows=2),
        PartSpec(F.SLOPE_INVERTED, 2, 2, slope_rows=1),
        PartSpec(F.SNOT_BRICK, 1, 1),
        PartSpec(F.ROUND_BRICK, 2, 2),
    ]
    faces = [LabelFace.FRONT, LabelFace.BACK, LabelFace.BACK, LabelFace.BACK]
    faces += [LabelFace.BACK, LabelFace.FRONT]
    for i, (spec, face) in enumerate(zip(shapes, faces, strict=True), start=1):
        coupons.append(
            Coupon(
                code=f"G{i}",
                model="M3",
                variable="shape",
                offset=0.0,
                kind="part",
                spec=spec,
                test="Vérifier l'aspect et l'emboîtement dessus/dessous avec de vraies LEGO.",
                label_face=face,
                label_size=2.2 if spec.plates == 1 else 3.0,
                index=i,
            )
        )
    return coupons


def m4_coupons(grid: GridSettings | None = None) -> list[Coupon]:
    """M4 : 10 briques 2×4 (Q) et 10 plaques 2×2 (K) au réglage retenu, sans variation."""
    lots = (
        ("Q", PartSpec(F.BRICK, 2, 4), 3.0),
        ("K", PartSpec(F.PLATE, 2, 2, plates=1), 2.2),
    )
    coupons: list[Coupon] = []
    for letter, spec, size in lots:
        coupons += _series(
            "M4",
            letter,
            "repeat",
            [0.0] * 10,
            lambda _i, spec=spec: ("part", spec),  # type: ignore[misc]
            "Emboîter sur une vraie LEGO, sous une vraie LEGO, puis avec une autre imprimée.",
            label_size=size,
        )
    return coupons


MODELS: dict[str, Callable[..., list[Coupon]]] = {
    "M1": m1_coupons,
    "M2": m2_coupons,
    "M3": m3_coupons,
    "M4": m4_coupons,
}

MODEL_TITLES = {
    "M1": "Plaque d'éprouvettes tenons / tubes / plots",
    "M2": "Plaque Technic : trous, axes, pins",
    "M3": "Plaque « spéciales » : barres, clips, longues plaques, formes",
    "M4": "Lot de répétabilité au réglage retenu",
}


def coupons_for(model: str, grid: GridSettings | None = None) -> list[Coupon]:
    try:
        factory = MODELS[model.upper()]
    except KeyError as error:
        raise ValueError(f"modèle inconnu : {model} (M1, M2, M3 ou M4)") from error
    return factory(grid)


# --- Géométrie ---------------------------------------------------------------


def engrave(shape: Any, text: str, face: LabelFace, bbox: Any, size: float, z_center: float) -> Any:
    """Grave ``text`` sur une face (avant −Y, arrière +Y, ou dessus en ``bbox.zmax``).

    ``z_center`` : hauteur du centre du texte sur une face latérale.
    """
    import cadquery as cq

    x_mid = (bbox.xmin + bbox.xmax) / 2
    if face is LabelFace.TOP:
        origin = (x_mid, (bbox.ymin + bbox.ymax) / 2, bbox.zmax)
        plane = cq.Plane(origin=origin, xDir=(1, 0, 0), normal=(0, 0, 1))
        z_center = 0.0
    elif face is LabelFace.FRONT:
        plane = cq.Plane(origin=(x_mid, bbox.ymin, 0), xDir=(1, 0, 0), normal=(0, -1, 0))
    else:
        plane = cq.Plane(origin=(x_mid, bbox.ymax, 0), xDir=(-1, 0, 0), normal=(0, 1, 0))
    label = (
        cq.Workplane(plane)
        .center(0, z_center)
        .text(text, size, -LABEL_DEPTH, kind="bold", halign="center", valign="center")
    )
    return shape.cut(label)


def build_coupon(coupon: Coupon, base: FabricationParams) -> Any:
    """Géométrie CadQuery de l'éprouvette, code gravé, sans compensation de retrait."""
    from brick_factory.parts import cad

    fab = coupon.fabrication(base)
    if coupon.kind == "pin":
        return cad.technic_pin(fab, grooves=coupon.index)
    if coupon.kind == "axle_tag":
        length = NOMINAL.axle_length(coupon.spec.studs_y)
        span = NOMINAL.axle_cross_width + fab.offsets.axle
        # L'étiquette recouvre le biseau : elle tient sur toute la section de l'axe.
        tag = cad._box(8.0, 8.0, span, y=-length / 2 - 4.0 + NOMINAL.axle_bevel_length)
        shape = cad.axle(length, fab).union(tag)
        return engrave(shape, coupon.code, LabelFace.TOP, tag.val().BoundingBox(), 3.0, 0.0)
    if coupon.kind == "axle_hole_block":
        width, length = NOMINAL.outer_size(1, coupon.spec.studs_y)
        height = AXLE_HOLE_BLOCK_HEIGHT
        shape = cad._box(width, length, height)
        for y in cad.grid(coupon.spec.studs_y):
            shape = shape.cut(cad.axle_hole_cutter(height + 0.2, fab).translate((0, y, -0.1)))
        z_center = height / 2
    elif coupon.kind == "part":
        shape = cad.build(coupon.spec, fab)
        z_center = NOMINAL.height(coupon.spec.plates) / 2
        if coupon.spec.family is F.SNOT_BRICK:
            z_center = 2.4  # sous le tenon latéral
    else:
        raise ValueError(f"type d'éprouvette inconnu : {coupon.kind}")
    bbox = shape.val().BoundingBox()
    return engrave(shape, coupon.code, coupon.label_face, bbox, coupon.label_size, z_center)
