"""Construction CadQuery des pièces paramétriques.

Portage en Python/CadQuery des principes de LEGO.scad (cfinke, MIT) : coque à
parois minces, nervures intérieures au droit des tenons, tubes sous les pièces
2×N, plots sous les 1×N, trous Technic avec lamage, pentes. Le code est réécrit
(pas de copie) et paramétré par :mod:`brick_factory.parts.nominal` (cotes
théoriques) et :class:`~brick_factory.geometry.fabrication.FabricationParams`
(décalages de calibration, chanfreins).

La compensation du retrait (mise à l'échelle) n'est pas faite ici mais au
passage en maillage (:mod:`brick_factory.parts.mesh`), pour garder une
géométrie CAO exacte.

CadQuery est importé à l'intérieur des fonctions (extra ``cad``).
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from brick_factory.geometry.fabrication import NOMINAL_FAB, FabricationParams
from brick_factory.parts.nominal import NOMINAL, NominalDimensions
from brick_factory.parts.spec import Family, PartSpec

if TYPE_CHECKING:
    import cadquery as cq

N = NOMINAL

RIB_WIDTH = 0.7
"""Largeur des nervures intérieures (LEGO.scad : 0,7 mm)."""
TECHNIC_SLEEVE_DIAMETER = 7.2
"""Manchon plein autour des trous Technic d'une brique 1×N."""
SIDE_STUD_Z = 5.6
"""Hauteur de l'axe du tenon latéral d'une brique SNOT (LDraw 87087 : 10 LDU sous le dessus)."""
EPS = 0.01
"""Recouvrement pour que les unions se soudent proprement."""


def grid(count: int, pitch: float = N.pitch) -> list[float]:
    """Positions centrées de ``count`` éléments espacés de ``pitch``."""
    return [(i - (count - 1) / 2) * pitch for i in range(count)]


def _cq() -> Any:
    import cadquery as cq

    return cq


def _box(sx: float, sy: float, sz: float, x: float = 0.0, y: float = 0.0, z: float = 0.0) -> Any:
    """Pavé de côtés ``sx, sy, sz`` dont le dessous est centré en ``(x, y, z)``."""
    cq = _cq()
    return cq.Workplane("XY").box(sx, sy, sz, centered=(True, True, False)).translate((x, y, z))


def _cylinders(
    points: list[tuple[float, float]], diameter: float, height: float, z: float = 0.0
) -> Any | None:
    if not points:
        return None
    cq = _cq()
    return (
        cq.Workplane("XY")
        .workplane(offset=z)
        .pushPoints(points)
        .circle(diameter / 2)
        .extrude(height)
    )


def _tubes(
    points: list[tuple[float, float]], outer: float, inner: float, height: float
) -> Any | None:
    if not points:
        return None
    cq = _cq()
    return cq.Workplane("XY").pushPoints(points).circle(outer / 2).circle(inner / 2).extrude(height)


def _union(base: Any, *others: Any | None) -> Any:
    for other in others:
        if other is not None:
            base = base.union(other)
    return base


def studs(
    xs: list[float],
    ys: list[float],
    z: float,
    fab: FabricationParams,
    nominal: NominalDimensions = N,
) -> Any | None:
    """Tenons pleins en ``z`` (dessus de la pièce), avec chanfrein d'entrée éventuel."""
    points = [(x, y) for x in xs for y in ys]
    diameter = nominal.stud_diameter + fab.offsets.stud
    solid = _cylinders(points, diameter, nominal.stud_height + EPS, z - EPS)
    if solid is not None and fab.stud_chamfer > 0:
        solid = solid.faces(">Z").edges().chamfer(min(fab.stud_chamfer, nominal.stud_height / 2))
    return solid


def bottom_features(
    nx: int,
    ny: int,
    height: float,
    fab: FabricationParams,
    *,
    center_y: float = 0.0,
    nominal: NominalDimensions = N,
    pins: bool = True,
) -> tuple[Any, Any | None]:
    """Cavité inférieure d'une zone ``nx × ny`` et ses éléments de serrage.

    Renvoie ``(cavité à retirer, éléments à ajouter)`` : nervures au droit des
    tenons, tubes (zones 2×N et plus) ou plots (zones 1×N).
    """
    width, length = nominal.outer_size(nx, ny)
    wall = nominal.wall_thickness
    cavity = _box(width - 2 * wall, length - 2 * wall, height, y=center_y, z=-EPS)
    off = fab.offsets
    xs = grid(nx)
    ys = [y + center_y for y in grid(ny)]
    added: Any | None = None

    # Nervures : de la paroi jusqu'au contact d'un tenon (0,3 mm nominal).
    rib_length = (
        nominal.pitch / 2 - nominal.gap_per_side - wall - nominal.stud_diameter / 2 + off.rib / 2
    )
    if rib_length > 0:
        ribs: list[Any] = []
        inner_x = width / 2 - wall
        inner_y = length / 2 - wall
        for y in ys:
            for sign in (-1, 1):
                x = sign * (inner_x - rib_length / 2 + EPS / 2)
                ribs.append(_box(rib_length + EPS, RIB_WIDTH, height, x, y))
        for x in xs:
            for sign in (-1, 1):
                y = center_y + sign * (inner_y - rib_length / 2 + EPS / 2)
                ribs.append(_box(RIB_WIDTH, rib_length + EPS, height, x, y))
        added = _union(ribs[0], *ribs[1:])

    if nx >= 2 and ny >= 2:
        points = [(x, y + center_y) for x in grid(nx - 1) for y in grid(ny - 1)]
        tubes = _tubes(
            points,
            nominal.tube_outer_diameter + off.tube,
            nominal.tube_inner_diameter,
            height,
        )
        added = _union(added, tubes) if added is not None else tubes
    elif pins and (nx >= 2 or ny >= 2):
        if nx == 1:
            points = [(0.0, y + center_y) for y in grid(ny - 1)]
        else:
            points = [(x, center_y) for x in grid(nx - 1)]
        plots = _cylinders(points, nominal.pin_diameter + off.pin, height)
        added = _union(added, plots) if added is not None else plots
    return cavity, added


def _elephant_foot(body: Any, fab: FabricationParams) -> Any:
    if fab.elephant_foot > 0:
        return body.edges("<Z").chamfer(fab.elephant_foot)
    return body


# --- Familles ----------------------------------------------------------------


def _box_part(spec: PartSpec, fab: FabricationParams, nominal: NominalDimensions) -> Any:
    """Briques, plaques, tuiles, briques Technic et SNOT."""
    width, length = nominal.outer_size(spec.studs_x, spec.studs_y)
    height = nominal.height(spec.plates)
    body = _elephant_foot(_box(width, length, height), fab)
    technic = spec.family is Family.TECHNIC_BRICK
    if spec.open_bottom:
        inner_h = height - nominal.top_thickness
        cavity, added = bottom_features(
            spec.studs_x, spec.studs_y, inner_h, fab, nominal=nominal, pins=not technic
        )
        body = body.cut(cavity)
        if added is not None:
            body = body.union(added)
    if technic:
        body = _technic_holes(body, spec, fab, nominal)
    if spec.studs:
        body = _union(body, studs(grid(spec.studs_x), grid(spec.studs_y), height, fab, nominal))
    if spec.family is Family.SNOT_BRICK:
        body = body.union(_side_stud(spec, fab, nominal, width, length))
    return body


def _side_stud(
    spec: PartSpec,
    fab: FabricationParams,
    nominal: NominalDimensions,
    width: float,
    length: float,
) -> Any:
    """Tenon latéral sur la face −Y (comme LDraw 87087)."""
    cq = _cq()
    diameter = nominal.stud_diameter + fab.offsets.stud
    solid = (
        cq.Workplane("XZ")
        .workplane(offset=length / 2 - EPS)
        .pushPoints([(x, SIDE_STUD_Z) for x in grid(spec.studs_x)])
        .circle(diameter / 2)
        .extrude(nominal.stud_height + EPS)
    )
    if fab.stud_chamfer > 0:
        solid = solid.faces("<Y").edges().chamfer(min(fab.stud_chamfer, nominal.stud_height / 2))
    return solid


def _technic_holes(
    body: Any, spec: PartSpec, fab: FabricationParams, nominal: NominalDimensions
) -> Any:
    """Trous Technic transversaux (axe X) entre les tenons d'une brique 1×N."""
    cq = _cq()
    width, _ = nominal.outer_size(spec.studs_x, spec.studs_y)
    z = nominal.technic_hole_z
    ys = grid(spec.studs_y - 1)
    if not ys:
        return body
    points = [(y, z) for y in ys]
    sleeve = (
        cq.Workplane("YZ")
        .workplane(offset=-width / 2)
        .pushPoints(points)
        .circle(TECHNIC_SLEEVE_DIAMETER / 2)
        .extrude(width)
    )
    body = body.union(sleeve)
    hole_d = nominal.technic_hole_diameter - fab.offsets.technic_hole
    holes = (
        cq.Workplane("YZ")
        .workplane(offset=-width / 2 - EPS)
        .pushPoints(points)
        .circle(hole_d / 2)
        .extrude(width + 2 * EPS)
    )
    bore_d = nominal.technic_hole_counterbore_diameter
    depth = nominal.technic_hole_counterbore_depth
    bores = []
    for start in (-width / 2 - EPS, width / 2 - depth):
        bores.append(
            cq.Workplane("YZ")
            .workplane(offset=start)
            .pushPoints(points)
            .circle(bore_d / 2)
            .extrude(depth + EPS)
        )
    return body.cut(holes).cut(bores[0]).cut(bores[1])


def _round_part(spec: PartSpec, fab: FabricationParams, nominal: NominalDimensions) -> Any:
    """Briques, plaques et tuiles rondes 1×1 et 2×2 (et n×n)."""
    if spec.studs_x != spec.studs_y:
        raise ValueError("une pièce ronde est carrée (1×1, 2×2…)")
    n = spec.studs_x
    diameter, _ = nominal.outer_size(n, n)
    height = nominal.height(spec.plates)
    body = _elephant_foot(_cylinders([(0.0, 0.0)], diameter, height), fab)
    inner_h = height - nominal.top_thickness
    if n == 1:
        # Douille qui serre un tenon : même diamètre que le tenon (nervure = serrage).
        socket = nominal.stud_diameter - fab.offsets.rib
        body = body.cut(_cylinders([(0.0, 0.0)], socket, inner_h + EPS, -EPS))
    else:
        cavity_d = diameter - 2 * nominal.wall_thickness
        body = body.cut(_cylinders([(0.0, 0.0)], cavity_d, inner_h + EPS, -EPS))
        # Encoches pour les tenons d'angle, qui débordent du cercle.
        corners = [(x, y) for x in grid(n) for y in grid(n)]
        body = body.cut(
            _cylinders(corners, nominal.stud_diameter - fab.offsets.rib, inner_h + EPS, -EPS)
        )
        tube_points = [(x, y) for x in grid(n - 1) for y in grid(n - 1)]
        tubes = _tubes(
            tube_points,
            nominal.tube_outer_diameter + fab.offsets.tube,
            nominal.tube_inner_diameter,
            inner_h + EPS,
        )
        body = _union(body, tubes)
    if spec.studs:
        body = _union(body, studs(grid(n), grid(n), height, fab, nominal))
    if n == 2 and spec.family is Family.ROUND_BRICK:
        # Moyeu : le tube central, plein, est percé en croix sur toute la hauteur pour qu'un
        # axe Technic entraîne la pièce (roue, hélice).
        core = _cylinders([(0.0, 0.0)], nominal.tube_inner_diameter + 2 * EPS, inner_h)
        depth = height + nominal.stud_height + 2 * EPS
        cross = axle_hole_cutter(depth, fab, nominal).translate((0, 0, -EPS))
        body = _union(body, core).cut(cross)
    return body


def _slope_profile(
    spec: PartSpec, nominal: NominalDimensions, inset: float = 0.0
) -> list[tuple[float, float]]:
    """Profil (Y, Z) d'une pente, éventuellement rentré de ``inset`` (intérieur)."""
    _, length = nominal.outer_size(spec.studs_x, spec.studs_y)
    height = nominal.height(spec.plates)
    lip = nominal.stud_height
    front, back = -length / 2, length / 2
    edge = front + spec.slope_rows * nominal.pitch
    if spec.family is Family.SLOPE:
        return [
            (front, 0.0),
            (back, 0.0),
            (back, height - inset),
            (edge, height - inset),
            (front, lip - inset),
        ]
    # Pente inversée : le dessous remonte vers l'avant.
    return [
        (back, 0.0 + inset),
        (edge, 0.0 + inset),
        (front, height - lip),
        (front, height),
        (back, height),
    ]


def _prism(profile: list[tuple[float, float]], width: float) -> Any:
    cq = _cq()
    return cq.Workplane("YZ").workplane(offset=-width / 2).polyline(profile).close().extrude(width)


def _slope_part(spec: PartSpec, fab: FabricationParams, nominal: NominalDimensions) -> Any:
    width, length = nominal.outer_size(spec.studs_x, spec.studs_y)
    height = nominal.height(spec.plates)
    body = _elephant_foot(_prism(_slope_profile(spec, nominal), width), fab)
    flat_rows = spec.studs_y - spec.slope_rows
    ys = grid(spec.studs_y)
    inner_h = height - nominal.top_thickness
    if spec.family is Family.SLOPE:
        run = spec.slope_rows * nominal.pitch
        rise = height - nominal.stud_height
        thickness = nominal.top_thickness * math.hypot(run, rise) / run
        clip = _prism(_slope_profile(spec, nominal, inset=thickness), width + 2)
        cavity, added = bottom_features(spec.studs_x, spec.studs_y, inner_h, fab, nominal=nominal)
        body = body.cut(cavity.intersect(clip))
        if added is not None:
            body = body.union(added.intersect(clip))
    else:
        # Seule la partie arrière (sous les rangées à tenons) est creuse.
        region_center = length / 2 - (flat_rows * nominal.pitch) / 2
        cavity, added = bottom_features(
            spec.studs_x, flat_rows, inner_h, fab, center_y=region_center, nominal=nominal
        )
        body = body.cut(cavity)
        if added is not None:
            body = body.union(added)
    if spec.studs:
        stud_ys = ys[spec.slope_rows :] if spec.family is Family.SLOPE else ys
        body = _union(body, studs(grid(spec.studs_x), stud_ys, height, fab, nominal))
    return body


CURVE_SEGMENTS = 24


def _curved_profile(
    spec: PartSpec, nominal: NominalDimensions, drop: float = 0.0
) -> list[tuple[float, float]]:
    """Profil (Y, Z) d'une pente courbe : quart d'ellipse bombé, de l'arrière vers l'avant."""
    _, length = nominal.outer_size(spec.studs_x, spec.studs_y)
    height = nominal.height(spec.plates)
    lip = nominal.plate_height / 2
    front, back = -length / 2, length / 2
    points = [(front, 0.0), (back, 0.0)]
    for i in range(CURVE_SEGMENTS + 1):
        t = i / CURVE_SEGMENTS  # 0 = arrière, 1 = avant
        y = back - t * length
        z = lip + (height - lip) * math.sqrt(max(0.0, 1 - t * t))
        points.append((y, max(z - drop, 0.05)))
    return points


def _curved_slope(spec: PartSpec, fab: FabricationParams, nominal: NominalDimensions) -> Any:
    width, _ = nominal.outer_size(spec.studs_x, spec.studs_y)
    height = nominal.height(spec.plates)
    body = _elephant_foot(_prism(_curved_profile(spec, nominal), width), fab)
    clip = _prism(_curved_profile(spec, nominal, drop=nominal.top_thickness * 1.4), width + 2)
    cavity, added = bottom_features(
        spec.studs_x, spec.studs_y, height - nominal.top_thickness, fab, nominal=nominal
    )
    body = body.cut(cavity.intersect(clip))
    if added is not None:
        body = body.union(added.intersect(clip))
    return body


def _arch(spec: PartSpec, fab: FabricationParams, nominal: NominalDimensions) -> Any:
    """Arche 1×N : deux piles d'un tenon, ouverture en demi-ellipse sous le linteau."""
    cq = _cq()
    width, length = nominal.outer_size(1, spec.studs_y)
    height = nominal.height(spec.plates)
    body = _elephant_foot(_box(width, length, height), fab)
    span = (spec.studs_y - 2) * nominal.pitch + 2 * nominal.gap_per_side
    rise = min(span / 2, height - nominal.plate_height / 2)
    opening = (
        cq.Workplane("YZ")
        .workplane(offset=-width / 2 - 1)
        .ellipse(span / 2, rise)
        .extrude(width + 2)
    )
    body = body.cut(opening)
    leg_h = min(height - nominal.top_thickness, rise)
    for y in (grid(spec.studs_y)[0], grid(spec.studs_y)[-1]):
        cavity, added = bottom_features(1, 1, leg_h, fab, center_y=y, nominal=nominal)
        body = body.cut(cavity)
        if added is not None:
            body = body.union(added)
    if spec.studs:
        body = _union(body, studs([0.0], grid(spec.studs_y), height, fab, nominal))
    return body


def axle(length: float, fab: FabricationParams, nominal: NominalDimensions = N) -> Any:
    """Axe en croix couché le long de Y, posé sur le plateau (Z de 0 à la largeur).

    Les branches sont arrondies au rayon de l'axe : il tourne ainsi dans un trou rond.
    Les bouts sont biseautés pour entrer facilement.
    """
    cq = _cq()
    span = nominal.axle_cross_width + fab.offsets.axle
    arm = nominal.axle_cross_arm + fab.offsets.axle
    bar_a = cq.Workplane("XY").box(span, length, arm, centered=(True, True, True))
    bar_b = cq.Workplane("XY").box(arm, length, span, centered=(True, True, True))
    bevel, depth = nominal.axle_bevel_length, nominal.axle_bevel_depth
    envelope = (
        cq.Workplane("XZ")
        .circle(span / 2)
        .extrude(length / 2, both=True)
        .faces("<Y or >Y")
        .chamfer(bevel, depth)
    )
    return bar_a.union(bar_b).intersect(envelope).translate((0, 0, span / 2))


def axle_hole_cutter(depth: float, fab: FabricationParams, nominal: NominalDimensions = N) -> Any:
    """Volume à retirer pour un trou en croix vertical (axe Z), centré en (0, 0)."""
    cq = _cq()
    span = nominal.axle_cross_width - fab.offsets.axle_hole
    arm = nominal.axle_cross_arm - fab.offsets.axle_hole
    a = cq.Workplane("XY").box(span, arm, depth, centered=(True, True, False))
    b = cq.Workplane("XY").box(arm, span, depth, centered=(True, True, False))
    return a.union(b)


PIN_LENGTH = 2 * N.pitch - 0.2
PIN_COLLAR_WIDTH = 1.6
PIN_COLLAR_DIAMETER = N.technic_hole_counterbore_diameter - 0.1
"""Collet logé dans les lamages de deux poutres voisines."""
PIN_BORE = 3.0
PIN_SLOT_WIDTH = 0.8


def technic_pin(fab: FabricationParams, nominal: NominalDimensions = N, grooves: int = 0) -> Any:
    """Pin Technic simplifié, debout (axe Z) : deux fûts fendus et un collet central.

    ``grooves`` : nombre d'encoches de repérage sur le collet (éprouvettes M2).
    """
    cq = _cq()
    shaft_d = nominal.technic_hole_diameter + fab.offsets.technic_pin
    body = cq.Workplane("XY").circle(shaft_d / 2).circle(PIN_BORE / 2).extrude(PIN_LENGTH)
    collar_z = PIN_LENGTH / 2 - PIN_COLLAR_WIDTH / 2
    collar = (
        cq.Workplane("XY")
        .workplane(offset=collar_z)
        .circle(PIN_COLLAR_DIAMETER / 2)
        .circle(PIN_BORE / 2)
        .extrude(PIN_COLLAR_WIDTH)
    )
    body = body.union(collar)
    slot_len = collar_z - 1.0
    for z in (-EPS, PIN_LENGTH - slot_len):
        body = body.cut(_box(shaft_d + 1, PIN_SLOT_WIDTH, slot_len + EPS, z=z))
    for i in range(grooves):
        angle = math.radians(90 + 360 * (i + 1) / (2 * grooves + 2))
        r = PIN_COLLAR_DIAMETER / 2
        notch = _box(1.0, 0.6, PIN_COLLAR_WIDTH + 2 * EPS, z=collar_z - EPS).translate(
            (r * math.cos(angle), r * math.sin(angle), 0)
        )
        body = body.cut(notch)
    return body


CLIP_WALL = 1.5
"""Épaisseur de l'anneau des clips (le clip dépasse de 5,5 mm, comme LDraw 4085c)."""
BAR_STANDOFF = 3.2
"""Écart entre la plaque et la barre d'une poignée (LDraw 48336)."""


def _clip_plate(spec: PartSpec, fab: FabricationParams, nominal: NominalDimensions) -> Any:
    """Plaque 1×1 à clip vertical (en U, axe vertical) sur la face +Y, comme LDraw 4085c."""
    base = _box_part(
        PartSpec(Family.PLATE, spec.studs_x, spec.studs_y, plates=spec.plates), fab, nominal
    )
    _, length = nominal.outer_size(spec.studs_x, spec.studs_y)
    height = nominal.height(spec.plates)
    inner = nominal.bar_diameter - fab.offsets.clip
    outer = inner + 2 * CLIP_WALL
    cy = length / 2 + outer / 2 - 0.3
    ring = _tubes([(0.0, cy)], outer, inner, height)
    opening = _box(inner * 0.8, outer, height + 2 * EPS, y=cy + outer / 2, z=-EPS)
    return base.union(ring).cut(opening)


def _bar_plate(spec: PartSpec, fab: FabricationParams, nominal: NominalDimensions) -> Any:
    """Plaque 1×N à barre horizontale sur le côté +X (comme une poignée)."""
    cq = _cq()
    base = _box_part(
        PartSpec(Family.PLATE, spec.studs_x, spec.studs_y, plates=spec.plates), fab, nominal
    )
    width, length = nominal.outer_size(spec.studs_x, spec.studs_y)
    bar_d = nominal.bar_diameter + fab.offsets.bar
    post = 1.2
    gap = BAR_STANDOFF
    x_bar = width / 2 + gap + bar_d / 2
    z_bar = bar_d / 2
    bar = cq.Workplane("XY").add(
        cq.Solid.makeCylinder(
            bar_d / 2, length, cq.Vector(x_bar, -length / 2, z_bar), cq.Vector(0, 1, 0)
        )
    )
    posts = [
        _box(gap + bar_d / 2 + EPS, post, bar_d, x=width / 2 + (gap + bar_d / 2) / 2, y=y)
        for y in (-length / 2 + post / 2, length / 2 - post / 2)
    ]
    return base.union(bar).union(posts[0]).union(posts[1])


def build(
    spec: PartSpec,
    fab: FabricationParams = NOMINAL_FAB,
    nominal: NominalDimensions = N,
) -> cq.Workplane:
    """Construit la pièce ``spec`` (CadQuery), sans compensation de retrait."""
    family = spec.family
    if family in (
        Family.BRICK,
        Family.PLATE,
        Family.TILE,
        Family.TECHNIC_BRICK,
        Family.SNOT_BRICK,
    ):
        result = _box_part(spec, fab, nominal)
    elif family in (Family.ROUND_BRICK, Family.ROUND_PLATE, Family.ROUND_TILE):
        result = _round_part(spec, fab, nominal)
    elif family in (Family.SLOPE, Family.SLOPE_INVERTED):
        result = _slope_part(spec, fab, nominal)
    elif family is Family.CURVED_SLOPE:
        result = _curved_slope(spec, fab, nominal)
    elif family is Family.ARCH:
        result = _arch(spec, fab, nominal)
    elif family is Family.TECHNIC_AXLE:
        result = axle(nominal.axle_length(spec.studs_y), fab, nominal)
    elif family is Family.TECHNIC_PIN:
        result = technic_pin(fab, nominal)
    elif family is Family.CLIP_PLATE:
        result = _clip_plate(spec, fab, nominal)
    elif family is Family.BAR_PLATE:
        result = _bar_plate(spec, fab, nominal)
    else:  # pragma: no cover - toutes les familles sont traitées
        raise ValueError(f"famille non gérée : {family}")
    return result  # type: ignore[no-any-return]
