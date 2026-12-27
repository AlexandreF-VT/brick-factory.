"""Répartition des pièces d'un modèle sur les plateaux : une couleur par plateau.

Pour chaque couleur, les pièces sont prises dans l'ordre de la notice et rangées tant que
le plateau n'est pas plein : le premier plateau imprimé sert aux premières étapes. Les
pièces qui demandent des supports ont leurs propres plateaux, pour que les autres n'en
reçoivent pas.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from brick_factory.errors import BrickFactoryError
from brick_factory.fabrication.meshes import PartMeshes, PrintablePart
from brick_factory.geometry.fabrication import FabricationParams
from brick_factory.project.model import BrickModel, PlacedBrick

MARGIN_MM = 12.0
SPACING_MM = 6.0
"""Entre deux pièces, bordure d'adhérence comprise."""
SPARE_RATE = 0.05
SMALL_MM = 17.0
"""Une « petite pièce » (rechange prévue) tient dans cette longueur."""
TINY_MM = 9.0
"""Une pièce minuscule a toujours au moins une rechange."""


COUPON_PREFIX = "eprouvette:"
"""Pièces d'une plaque de calibration : jamais rangées dans le stock."""
SHAPE_PREFIX = "forme:"
"""Forme lisse imprimée d'un bloc : ce n'est pas une brique, elle n'entre pas en stock."""
NOT_BRICKS = (COUPON_PREFIX, SHAPE_PREFIX)


class Options(BaseModel):
    """Choix de fabrication d'un modèle."""

    model_config = ConfigDict(extra="forbid")

    layer_height: float = 0.12
    nozzle: float = 0.4
    """Diamètre de buse en mm : 0,4, ou 0,2 pour une minifig."""
    spares: bool = True
    use_stock: bool = False
    max_pieces: int | None = Field(None, ge=1)
    printer: str = "bambu_x2d"
    filament: str = "abs_generic"
    calibration: str | None = None
    """Profil calibré. Vide : celui en service ; ``aucun`` : réglages de départ."""
    infill: int | None = Field(None, ge=0, le=100)
    """Remplissage en % ; vide : celui du profil de filament, prévu pour des briques."""
    size_mm: float | None = Field(None, gt=0, le=1000)
    """Forme lisse seulement : plus grande dimension imprimée ; vide : celle de la forme."""
    color: str | None = None
    """Forme lisse seulement : couleur du filament ; vide : celle proposée avec la forme."""


class Item(BaseModel):
    """Une pièce posée sur un plateau ; ``x`` et ``y`` en donnent le centre (mm)."""

    part: str
    name: str
    x: float
    y: float
    spare: bool = False


class Sliced(BaseModel):
    """Résultat de la découpe d'un plateau."""

    file: str
    sha256: str
    seconds: int
    grams: float
    slicer: str
    warnings: list[str] = Field(default_factory=list)
    tuning: dict[str, int] = Field(default_factory=dict)
    """Corrections tirées des notes d'impression (voir ``project/quality.py``)."""


class Plate(BaseModel):
    number: int
    color_code: int
    color_name: str
    color_value: str
    supports: bool
    first_step: int
    """Première étape de la notice qui a besoin de ce plateau."""
    items: list[Item]
    volume_cm3: float
    file: str = ""
    sha256: str = ""
    sliced: Sliced | None = None
    error: str = ""

    def parts(self) -> Counter[str]:
        return Counter(item.part for item in self.items)


class Skipped(BaseModel):
    part: str
    name: str
    color: str
    count: int
    reason: str


class FabricationPlan(BaseModel):
    project: str
    version: int
    digest: str
    options: Options
    plates: list[Plate]
    skipped: list[Skipped] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    from_stock: int = 0
    fabrication: FabricationParams | None = None
    """Réglages d'emboîtement employés (vide : plan d'avant la 1.2.0)."""
    fit_base: str = ""
    """Réglages d'emboîtement avant la correction des notes ; vide si ce ne sont pas des briques."""
    fit_level: int = 0
    app: str = ""

    def plate(self, number: int) -> Plate:
        for plate in self.plates:
            if plate.number == number:
                return plate
        raise BrickFactoryError(f"plateau {number} inconnu (il y en a {len(self.plates)})")


@dataclass(frozen=True)
class Wanted:
    part: PrintablePart
    name: str
    step: int
    spare: bool = False


def make_plates(
    model: BrickModel,
    meshes: PartMeshes,
    options: Options,
    bed: tuple[float, float, float],
    steps: Sequence[int] | None = None,
    stock: dict[tuple[str, int], int] | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> tuple[list[Plate], list[Skipped], int]:
    """Plateaux, pièces écartées, et nombre de pièces prises dans le stock.

    ``steps`` : rang d'utilisation de chaque brique dans la notice.
    """
    ranks = steps or [b.step for b in model.bricks]
    groups: dict[tuple[str, int], list[tuple[int, PlacedBrick]]] = defaultdict(list)
    for rank, brick in zip(ranks, model.bricks, strict=True):
        groups[brick.ldraw_id, brick.color_code].append((rank, brick))

    skipped: list[Skipped] = []
    wanted: dict[tuple[int, bool], list[Wanted]] = defaultdict(list)
    colors = {b.color_code: (b.color_name, b.color_value) for b in model.bricks}
    left = dict(stock or {}) if options.use_stock else {}
    taken = 0
    for done, ((ldraw_id, color), uses) in enumerate(sorted(groups.items()), start=1):
        first = uses[0][1]
        uses.sort(key=lambda use: use[0])
        have = min(left.get((ldraw_id, color), 0), len(uses))
        taken += have
        uses = uses[have:]
        if uses:
            part, reason = _printable(first, meshes, bed)
            if part is None:
                skipped.append(
                    Skipped(
                        part=ldraw_id,
                        name=first.name,
                        color=first.color_name,
                        count=len(uses),
                        reason=reason,
                    )
                )
            else:
                group = wanted[color, part.supports]
                group += [Wanted(part, first.name, rank) for rank, _ in uses]
                if options.spares:
                    last = uses[-1][0]
                    extra = spares(part.size, len(uses))
                    group += [Wanted(part, first.name, last, spare=True)] * extra
        if progress:
            progress(done, len(groups))

    plates = []
    for (color, supports), group in wanted.items():
        group.sort(key=lambda w: (w.step, w.part.ldraw_id, w.spare))
        for placed in fill(group, bed, options.max_pieces):
            name, value = colors[color]
            plates.append(
                Plate(
                    number=0,
                    color_code=color,
                    color_name=name,
                    color_value=value,
                    supports=supports,
                    first_step=min(w.step for w, _, _ in placed),
                    items=[
                        Item(part=w.part.ldraw_id, name=w.name, x=x, y=y, spare=w.spare)
                        for w, x, y in placed
                    ],
                    volume_cm3=sum(w.part.volume_mm3 for w, _, _ in placed) / 1000,
                )
            )
    plates.sort(key=lambda p: (p.first_step, -len(p.items), p.color_code))
    for number, plate in enumerate(plates, start=1):
        plate.number = number
    return plates, skipped, taken


def spares(size: tuple[float, float, float], count: int) -> int:
    """Pièces de rechange : 5 % des petites pièces, au moins une si elle est minuscule."""
    longest = max(size)
    if longest > SMALL_MM:
        return 0
    extra = round(count * SPARE_RATE)
    return max(1, extra) if longest <= TINY_MM else extra


def _printable(
    brick: PlacedBrick, meshes: PartMeshes, bed: tuple[float, float, float]
) -> tuple[PrintablePart | None, str]:
    if brick.flexible:
        return None, "pièce souple : à acheter ou à remplacer"
    try:
        part = meshes.get(brick.ldraw_id)
    except BrickFactoryError as error:
        return None, str(error)
    room = (bed[0] - 2 * MARGIN_MM, bed[1] - 2 * MARGIN_MM)
    if part.size[0] > room[0] or part.size[1] > room[1] or part.size[2] > bed[2]:
        size = " × ".join(f"{v:.0f}" for v in part.size)
        return None, f"trop grande pour le plateau ({size} mm)"
    return part, ""


def fill(
    group: list[Wanted], bed: tuple[float, float, float], limit: int | None
) -> Iterable[list[tuple[Wanted, float, float]]]:
    """Le plus de pièces possible sur chaque plateau, sans changer l'ordre des plateaux."""
    while group:
        # Recherche du plus long début qui tient, rangé au mieux.
        low, high = 1, min(len(group), limit or len(group))
        while low < high:
            middle = math.ceil((low + high) / 2)
            if pack([w.part.size for w in group[:middle]], bed) is None:
                high = middle - 1
            else:
                low = middle
        places = pack([w.part.size for w in group[:low]], bed)
        assert places is not None  # une pièce seule tient : vérifié par _printable
        yield [(w, x, y) for w, (x, y) in zip(group[:low], places, strict=True)]
        group = group[low:]


def pack(
    sizes: Sequence[tuple[float, float, float]], bed: tuple[float, float, float]
) -> list[tuple[float, float]] | None:
    """Rangées, les plus profondes d'abord. Centres, ou ``None`` si tout ne tient pas."""
    width, depth = bed[0] - 2 * MARGIN_MM, bed[1] - 2 * MARGIN_MM
    places: list[tuple[float, float]] = [(0.0, 0.0)] * len(sizes)
    x = y = row = 0.0
    for index in sorted(range(len(sizes)), key=lambda i: (-sizes[i][1], -sizes[i][0], i)):
        w, d, _ = sizes[index]
        if x > 0 and x + w > width:
            x, y, row = 0.0, y + row + SPACING_MM, 0.0
        if x + w > width or y + d > depth:
            return None
        places[index] = (MARGIN_MM + x + w / 2, MARGIN_MM + y + d / 2)
        x += w + SPACING_MM
        row = max(row, d)
    # Centré sur le plateau : la chaleur y est la plus régulière.
    right = max(px + sizes[i][0] / 2 for i, (px, _) in enumerate(places))
    top = max(py + sizes[i][1] / 2 for i, (_, py) in enumerate(places))
    dx, dy = (bed[0] - MARGIN_MM - right) / 2, (bed[1] - MARGIN_MM - top) / 2
    return [(round(px + dx, 3), round(py + dy, 3)) for px, py in places]


def bill(plan: FabricationPlan) -> list[dict[str, Any]]:
    """Pièces à imprimer, par type et couleur."""
    counts: Counter[tuple[str, str, str]] = Counter()
    extra: Counter[tuple[str, str, str]] = Counter()
    for plate in plan.plates:
        for item in plate.items:
            key = (item.part, item.name, plate.color_name)
            counts[key] += 1
            extra[key] += item.spare
    return [
        {"part": part, "name": name, "color": color, "count": count, "spares": extra[key]}
        for key, count in counts.most_common()
        for part, name, color in [key]
    ]
