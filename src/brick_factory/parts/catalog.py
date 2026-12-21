"""Catalogue des pièces paramétriques des vagues 1 à 3 (plan v3, section 6.2).

Chaque entrée porte, quand il existe, le numéro LDraw de la pièce LEGO
équivalente : il sert à comparer notre géométrie à celle de la bibliothèque
LDraw (:mod:`brick_factory.sources.ldraw_geometry`). Les tailles sans
équivalent LEGO restent disponibles (pièces personnalisées du moteur).
"""

from __future__ import annotations

from functools import cache

from brick_factory.parts.spec import Family, PartSpec

F = Family

# (largeur, longueur) -> numéro LDraw
_BRICKS = {
    (1, 1): "3005",
    (1, 2): "3004",
    (1, 3): "3622",
    (1, 4): "3010",
    (1, 6): "3009",
    (1, 8): "3008",
    (1, 10): "6111",
    (1, 12): "6112",
    (1, 16): "2465",
    (2, 2): "3003",
    (2, 3): "3002",
    (2, 4): "3001",
    (2, 6): "2456",
    (2, 8): "3007",
    (2, 10): "3006",
    (4, 6): "2356",
    (4, 10): "6212",
    (4, 12): "4202",
}
_TALL_BRICKS = {  # (largeur, longueur, plaques)
    (1, 1, 15): "2453b",
    (1, 2, 6): "3245c",
    (1, 2, 15): "2454b",
    (1, 4, 9): "49311",
    (1, 6, 15): "3754",
    (2, 2, 9): "30145",
}
_PLATES = {
    (1, 1): "3024",
    (1, 2): "3023",
    (1, 3): "3623",
    (1, 4): "3710",
    (1, 6): "3666",
    (1, 8): "3460",
    (1, 10): "4477",
    (1, 12): "60479",
    (2, 2): "3022",
    (2, 3): "3021",
    (2, 4): "3020",
    (2, 6): "3795",
    (2, 8): "3034",
    (2, 10): "3832",
    (2, 12): "2445",
    (2, 16): "4282",
    (3, 3): "11212",
    (4, 4): "3031",
    (4, 6): "3032",
    (4, 8): "3035",
    (4, 10): "3030",
    (4, 12): "3029",
    (6, 6): "3958",
    (6, 8): "3036",
    (6, 10): "3033",
    (6, 12): "3028",
    (6, 14): "3456",
    (6, 16): "3027",
    (6, 24): "3026",
    (8, 8): "41539",
    (8, 16): "92438",
    (16, 16): "91405",
}
_TILES = {
    (1, 1): "3070b",
    (1, 2): "3069b",
    (1, 3): "63864",
    (1, 4): "2431",
    (1, 6): "6636",
    (1, 8): "4162",
    (2, 2): "3068b",
    (2, 4): "87079",
    (6, 6): "10202",
}
_ROUNDS = [
    PartSpec(F.ROUND_BRICK, 1, 1, plates=3, ldraw_id="3062b"),
    PartSpec(F.ROUND_BRICK, 2, 2, plates=3, ldraw_id="3941"),
    PartSpec(F.ROUND_PLATE, 1, 1, plates=1, ldraw_id="4073"),
    PartSpec(F.ROUND_PLATE, 2, 2, plates=1, ldraw_id="4032"),
    PartSpec(F.ROUND_TILE, 1, 1, plates=1, studs=False, ldraw_id="98138"),
    PartSpec(F.ROUND_TILE, 2, 2, plates=1, studs=False, ldraw_id="14769"),
]
# Pentes : (profondeur, largeur, rangées inclinées) -> numéro LDraw
_SLOPES = {
    (2, 1, 1): "3040",
    (2, 2, 1): "3039",
    (2, 3, 1): "3038",
    (2, 4, 1): "3037",
    (3, 1, 2): "4286",
    (3, 2, 2): "3298",
    (3, 4, 2): "3297",
}
_SLOPES_INVERTED = {
    (2, 1, 1): "3665",
    (2, 2, 1): "3660",
    (3, 1, 2): "4287",
    (3, 2, 2): "3747",
}
_TECHNIC_BRICKS = {
    2: "3700",
    4: "3701",
    6: "3894",
    8: "3702",
    10: "2730",
    12: "3895",
    14: "32018",
    16: "3703",
}
_AXLES = {3: "4519", 4: "3705", 5: "32073", 6: "3706", 8: "3707", 10: "3737", 12: "3708"}


@cache
def catalog() -> tuple[PartSpec, ...]:
    """Toutes les pièces paramétriques connues, dans un ordre stable."""
    parts: list[PartSpec] = []
    parts += [PartSpec(F.BRICK, x, y, plates=3, ldraw_id=i) for (x, y), i in _BRICKS.items()]
    parts += [
        PartSpec(F.BRICK, x, y, plates=p, ldraw_id=i) for (x, y, p), i in _TALL_BRICKS.items()
    ]
    parts += [PartSpec(F.PLATE, x, y, plates=1, ldraw_id=i) for (x, y), i in _PLATES.items()]
    parts += [
        PartSpec(F.TILE, x, y, plates=1, studs=False, ldraw_id=i) for (x, y), i in _TILES.items()
    ]
    parts += _ROUNDS
    parts += [
        PartSpec(F.SLOPE, w, d, plates=3, slope_rows=r, ldraw_id=i)
        for (d, w, r), i in _SLOPES.items()
    ]
    parts += [
        PartSpec(F.SLOPE_INVERTED, w, d, plates=3, slope_rows=r, ldraw_id=i)
        for (d, w, r), i in _SLOPES_INVERTED.items()
    ]
    parts += [
        PartSpec(F.ARCH, 1, 4, plates=3, ldraw_id="3659"),
        PartSpec(F.ARCH, 1, 6, plates=3, ldraw_id="3455"),
        PartSpec(F.ARCH, 1, 6, plates=6, ldraw_id="3307"),
        PartSpec(F.CURVED_SLOPE, 2, 2, plates=2, studs=False, ldraw_id="15068"),
        PartSpec(F.CURVED_SLOPE, 1, 2, plates=2, studs=False, ldraw_id="11477"),
    ]
    parts += [PartSpec(F.TECHNIC_BRICK, 1, n, ldraw_id=i) for n, i in _TECHNIC_BRICKS.items()]
    parts += [PartSpec(F.TECHNIC_AXLE, 1, n, ldraw_id=i) for n, i in _AXLES.items()]
    parts += [
        PartSpec(F.TECHNIC_PIN, 1, 2, ldraw_id="3673"),
        PartSpec(F.SNOT_BRICK, 1, 1, ldraw_id="87087"),
        PartSpec(F.CLIP_PLATE, 1, 1, plates=1, ldraw_id="4085c"),
        PartSpec(F.BAR_PLATE, 1, 2, plates=1, ldraw_id="48336"),
    ]
    return tuple(parts)


def by_id() -> dict[str, PartSpec]:
    return {spec.part_id: spec for spec in catalog()}


def get(part_id: str) -> PartSpec:
    """Retrouve une pièce par identifiant interne (``brick_2x4``) ou numéro LDraw (``3001``)."""
    table = by_id()
    if part_id in table:
        return table[part_id]
    for spec in catalog():
        if spec.ldraw_id is not None and spec.ldraw_id == part_id.removesuffix(".dat"):
            return spec
    raise KeyError(f"pièce inconnue : {part_id}")
