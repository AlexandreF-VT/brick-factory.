"""Mosaïque : une photo en pièces rondes d'un tenon, sur une grande plaque.

La photo reste sur le Mac : elle est lue, recadrée et réduite ici, puis oubliée. Seule la
grille de couleurs est gardée avec le modèle.
"""

from __future__ import annotations

import contextlib
import io
import json
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from brick_factory.engine.form import lab
from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.parts.colors import Color, resolve_color
from brick_factory.project.model import Brick, place

if TYPE_CHECKING:
    import numpy as np
    from PIL import Image

    from brick_factory.project.store import Store, Version
    from brick_factory.sources.ldraw_geometry import LDrawLibrary

MOSAIC_FILE = "mosaic.json"
#: Côté d'une plaque de base, en tenons : elle tient à l'aise sur le plateau de la X2D.
SECTION = 16
SIZES = (16, 32, 48, 64)
#: Photo la plus grande acceptée, en pixels : au-delà, ce n'est plus une photo.
_MAX_PIXELS = 120_000_000

Tones = Literal["couleurs", "gris", "sépia"]
PALETTES: dict[str, tuple[str, ...]] = {
    "gris": ("noir", "gris foncé", "gris clair", "blanc"),
    "sépia": ("marron", "beige foncé", "beige", "blanc"),
    "couleurs": (
        "noir", "blanc", "gris clair", "gris foncé", "rouge", "bleu", "vert", "jaune", "orange",
        "marron", "beige", "beige foncé", "bleu clair", "rose", "vert foncé", "bleu foncé",
    ),
}  # fmt: skip


class Mosaic(BaseModel):
    """Réglages d'une mosaïque."""

    model_config = ConfigDict(extra="forbid")

    width: Literal[16, 32, 48, 64] = 32
    """Tenons en largeur ; 32 = 26 cm."""
    height: Literal[16, 32, 48, 64] = 32
    tones: Tones = "gris"
    max_colors: int = Field(6, ge=2, le=12)
    """Nombre de bobines, au plus."""
    dither: bool = False
    """Mélange les teintes par points : plus de nuances de loin, plus de grain de près."""
    contrast: float = Field(1.2, ge=0.5, le=2.5)
    brightness: float = Field(1.0, ge=0.5, le=1.8)
    zoom: float = Field(1.0, ge=1.0, le=6.0)
    x: float = Field(0.5, ge=0, le=1)
    """Point de la photo au centre du cadre : 0 à gauche, 1 à droite."""
    y: float = Field(0.4, ge=0, le=1)
    """0 en haut, 1 en bas ; un visage est souvent un peu au-dessus du milieu."""


class Grid(BaseModel):
    """Résultat : un rang de couleur par tenon, ligne du haut d'abord."""

    colors: list[int]
    """Codes LDraw."""
    rows: list[list[int]]

    def counts(self) -> list[tuple[Color, int]]:
        found = Counter(n for row in self.rows for n in row)
        return [(resolve_color(self.colors[n]), count) for n, count in found.most_common()]


def open_photo(source: Path | bytes) -> Image.Image:
    """Photo droite, en sRGB."""
    from PIL import Image, ImageCms, ImageOps, UnidentifiedImageError

    try:
        file = Image.open(io.BytesIO(source) if isinstance(source, bytes) else source.expanduser())
        if file.width * file.height > _MAX_PIXELS:
            raise BrickFactoryError("photo trop grande (120 millions de pixels au plus)")
        # Un JPEG de téléphone se lit directement en plus petit : bien plus rapide.
        file.draft("RGB", (1600, 1600))
        profile = file.info.get("icc_profile")
        image: Image.Image = ImageOps.exif_transpose(file)
    except FileNotFoundError as error:
        raise NotFoundError(f"photo introuvable : {source!s}") from error
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
        raise BrickFactoryError(
            "photo illisible : la donner en JPEG, PNG ou WebP (sur le Mac, Aperçu exporte une "
            "photo HEIC en JPEG)"
        ) from error
    if image.mode in ("RGBA", "LA", "P"):  # un fond transparent devient blanc
        layer = image.convert("RGBA")
        image = Image.new("RGB", layer.size, "white")
        image.paste(layer, mask=layer.getchannel("A"))
    elif profile and image.mode == "RGB":
        # Profil abîmé : les couleurs telles quelles.
        with contextlib.suppress(ImageCms.PyCMSError):
            source_profile = ImageCms.ImageCmsProfile(io.BytesIO(profile))
            target = ImageCms.createProfile("sRGB")
            image = ImageCms.profileToProfile(image, source_profile, target) or image
    return image.convert("RGB")


def crop_box(size: tuple[int, int], options: Mosaic) -> tuple[float, float, float, float]:
    """Cadre au format de la mosaïque, dans la photo."""
    width, height = size
    ratio = options.width / options.height
    wide = min(width, height * ratio) / options.zoom
    tall = wide / ratio
    left = min(max(options.x * width - wide / 2, 0), width - wide)
    top = min(max(options.y * height - tall / 2, 0), height - tall)
    return left, top, left + wide, top + tall


def pixels(photo: Image.Image, options: Mosaic) -> Grid:
    """Réduit la photo à une couleur par tenon."""
    import numpy as np
    from PIL import Image, ImageEnhance, ImageOps

    small = photo.resize(
        (options.width, options.height), Image.Resampling.HAMMING, box=crop_box(photo.size, options)
    )
    if options.tones != "couleurs":
        small = ImageOps.autocontrast(small.convert("L"), cutoff=1).convert("RGB")
    small = ImageEnhance.Contrast(small).enhance(options.contrast)
    small = ImageEnhance.Brightness(small).enhance(options.brightness)
    colors = [resolve_color(name) for name in PALETTES[options.tones]]
    target = np.array([c.rgb for c in colors], dtype=float)
    values = np.asarray(small, dtype=float)
    if options.tones == "sépia":  # même clarté, dans les bruns
        light = values.mean(axis=2) / 255
        ramp = target[np.argsort(lab(target)[:, 0])]
        steps = lab(ramp)[:, 0]
        wanted = lab(np.repeat(light[..., None] * 255, 3, axis=2))[..., 0]
        wanted = steps[0] + (steps[-1] - steps[0]) * wanted / 100
        values = np.stack([np.interp(wanted, steps, ramp[:, k]) for k in range(3)], axis=2)
    ranks = _nearest(values, target, dither=False)
    kept = _best(values, target, ranks, options.max_colors)
    ranks = _nearest(values, target[kept], options.dither)
    used = sorted({int(n) for n in np.unique(ranks)})
    place_of = {n: k for k, n in enumerate(used)}
    return Grid(
        colors=[colors[kept[n]].code for n in used],
        rows=[[place_of[int(n)] for n in row] for row in ranks],
    )


def _nearest(values: np.ndarray, target: np.ndarray, dither: bool) -> np.ndarray:
    """Rang de la teinte la plus proche à l'œil ; ``dither`` reporte l'écart aux voisins."""
    import numpy as np

    goal = lab(target)
    if not dither:
        away = np.linalg.norm(lab(values)[:, :, None] - goal[None, None], axis=3)
        nearest: np.ndarray = away.argmin(axis=2)
        return nearest
    height, width, _ = values.shape
    left = values.copy()
    ranks = np.zeros((height, width), dtype=int)
    for y in range(height):
        # Une ligne sur deux de droite à gauche : pas de traînées.
        way = 1 if y % 2 == 0 else -1
        for x in range(width)[::way]:
            wanted = np.clip(left[y, x], 0, 255)
            n = int(np.linalg.norm(lab(wanted) - goal, axis=1).argmin())
            ranks[y, x] = n
            error = (wanted - target[n]) * 0.85
            for dx, dy, part in ((way, 0, 7), (-way, 1, 3), (0, 1, 5), (way, 1, 1)):
                if 0 <= x + dx < width and y + dy < height:
                    left[y + dy, x + dx] += error * part / 16
    return ranks


def _best(values: np.ndarray, target: np.ndarray, ranks: np.ndarray, limit: int) -> list[int]:
    """Retire une à une les teintes dont l'absence se voit le moins."""
    import numpy as np

    kept = [int(n) for n in np.unique(ranks)]
    away = np.linalg.norm(
        lab(values).reshape(-1, 1, 3) - lab(target)[None], axis=2
    )  # (tenons, teintes)
    while len(kept) > limit:
        loss = [away[:, [k for k in kept if k != n]].min(axis=1).sum() for n in kept]
        kept.pop(int(np.argmin(loss)))
    return kept


# --- Briques ---------------------------------------------------------------------------


def bricks(grid: Grid, board: str = "noir") -> list[Brick]:
    """Plaques de base, renforts dessous, puis un plot rond par tenon, section par section."""
    height, width = len(grid.rows), len(grid.rows[0])
    made = _back(width, height, board)
    base = 2 if made else 0
    step = max((b.step for b in made), default=0) + 1
    level = 1 if made else 0
    for y in range(0, height, SECTION):
        for x in range(0, width, SECTION):
            made.append(Brick(part="plate_16x16", color=board, x=x, y=y, z=level, step=step))
    # Section par section, d'en bas à gauche vers le haut ; une couleur par étape.
    step += 1
    for y in range(0, height, SECTION):
        for x in range(0, width, SECTION):
            by_color: dict[int, list[tuple[int, int]]] = {}
            for j in range(y, y + SECTION):
                row = grid.rows[height - 1 - j]  # la photo se lit du haut, la plaque du bas
                for i in range(x, x + SECTION):
                    by_color.setdefault(row[i], []).append((i, j))
            for rank, cells in sorted(by_color.items(), key=lambda c: -len(c[1])):
                made += [
                    Brick(
                        part="round_plate_1x1",
                        color=grid.colors[rank],
                        x=i,
                        y=j,
                        z=max(1, base),
                        step=step,
                    )
                    for i, j in cells
                ]
                step += 1
    return made


def _back(width: int, height: int, color: str) -> list[Brick]:
    """Bandes sous les joints, et patins aux coins : tout tient, et repose à plat."""
    if width == SECTION and height == SECTION:
        return []
    found = [
        Brick(part="plate_2x16", color=color, x=x - 1, y=y, z=0, step=1)
        for x in range(SECTION, width, SECTION)
        for y in range(8, height - 8, SECTION)
    ]
    # Aux deux bouts de chaque joint vertical, la moitié restante.
    found += [
        Brick(part="plate_2x8", color=color, x=x - 1, y=y, z=0, step=1)
        for x in range(SECTION, width, SECTION)
        for y in (0, height - 8)
    ]
    for y in range(SECTION, height, SECTION):
        for x in range(0, width, SECTION):
            # Entre les bandes verticales, qui occupent un tenon de chaque côté du joint.
            start = x + (1 if x else 0)
            stop = x + SECTION - (1 if x + SECTION < width else 0)
            found += _strip(start, stop, y - 1, color)
    corners = [(x, y) for x in (0, width - 2) for y in (0, height - 2)]
    found += [Brick(part="plate_2x2", color=color, x=x, y=y, z=0, step=1) for x, y in corners]
    return found


def _strip(start: int, stop: int, y: int, color: str) -> list[Brick]:
    """Bande horizontale de 2 tenons de large."""
    found, x = [], start
    while x < stop:
        size = next(n for n in (16, 12, 10, 8, 6, 4, 3, 2) if n <= stop - x and stop - x - n != 1)
        found.append(Brick(part=f"plate_2x{size}", color=color, x=x, y=y, z=0, rot=90, step=1))
        x += size
    return found


def picture(grid: Grid, side: int = 12) -> bytes:
    """Aperçu : la mosaïque vue de dessus, en PNG."""
    from PIL import Image, ImageDraw

    height, width = len(grid.rows), len(grid.rows[0])
    colors = [resolve_color(code) for code in grid.colors]
    scale = 2
    unit = side * scale
    image = Image.new("RGB", (width * unit, height * unit), "#1B2A34")
    draw = ImageDraw.Draw(image)
    for j, row in enumerate(grid.rows):
        for i, n in enumerate(row):
            box = (i * unit + 1, j * unit + 1, (i + 1) * unit - 2, (j + 1) * unit - 2)
            draw.ellipse(box, fill=colors[n].value)
    out = io.BytesIO()
    image.resize((width * side, height * side), Image.Resampling.BOX).save(out, "PNG")
    return out.getvalue()


def facts(grid: Grid) -> dict[str, Any]:
    height, width = len(grid.rows), len(grid.rows[0])
    return {
        "size_mm": [width * 8, height * 8],
        "pieces": len(bricks(grid)),
        "colors": [
            {"name": c.name, "code": c.code, "value": c.value, "count": n} for c, n in grid.counts()
        ],
    }


def create(
    store: Store,
    project: str,
    photo: Path | bytes,
    options: Mosaic,
    library: LDrawLibrary | None = None,
) -> tuple[Version, Grid]:
    """Enregistre la mosaïque comme nouvelle version d'un projet, créé au besoin."""
    from brick_factory import shapes

    grid = pixels(open_photo(photo), options)
    try:
        found = store.project(project)
        if found.latest:
            shapes.require_bricks(store, store.version(found.id))
    except NotFoundError:
        found = store.create_project(project)
    model = place(found.name, bricks(grid), library, library.root if library else None)
    details = {"options": options.model_dump(), **grid.model_dump()}
    note = (
        f"Mosaïque de {options.width} × {options.height} tenons, "
        f"{len(grid.colors)} teintes ({options.tones})"
    )
    files = {MOSAIC_FILE: json.dumps(details, ensure_ascii=False)}
    return store.add_version(found.id, model, model.to_ldraw(library), note, files), grid


def is_mosaic(store: Store, version: Version) -> bool:
    return MOSAIC_FILE in store.load_files(version, [MOSAIC_FILE])
