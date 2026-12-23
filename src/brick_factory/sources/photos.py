"""Photos d'un objet : lecture, contrôle, planche numérotée, copie prête à envoyer.

Les photos d'origine ne sont jamais modifiées. La copie envoyée à un service en ligne est
redressée, réduite, et débarrassée de ses informations cachées (lieu, date, appareil).
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from brick_factory.errors import BrickFactoryError, NotFoundError

if TYPE_CHECKING:
    from PIL import Image

MAX_PHOTOS = 12
#: Côté le plus long de la copie envoyée : les services travaillent en 1024 pixels au plus.
SENT_PX = 2048
#: Les photos sont comparées à cette taille : la netteté dépend de l'échelle.
_MEASURE_PX = 640
_HEIC = (".heic", ".heif")

#: Zone à garder, en fractions de l'image : gauche, haut, droite, bas.
Crop = tuple[float, float, float, float]


@dataclass
class PhotoCheck:
    """Qualité technique d'une photo. Le choix de l'angle revient à celui qui la regarde."""

    number: int
    name: str
    width: int
    height: int
    sharpness: float
    """Contraste des détails fins : sous 5, la photo est floue ou vide de détails."""
    score: float
    """De 0 à 1."""
    notes: list[str] = field(default_factory=list)


def open_photo(path: Path) -> Image.Image:
    """Photo redressée, en RGB, ou RGBA si elle est déjà détourée."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    path = path.expanduser()
    if not path.is_file():
        raise NotFoundError(f"photo introuvable : {path}")
    try:
        if path.suffix.lower() in _HEIC:
            return _open_heic(path)
        with Image.open(path) as source:
            image = ImageOps.exif_transpose(source)
            cut_out = "A" in image.getbands() or "transparency" in image.info
            return image.convert("RGBA" if cut_out else "RGB")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
        raise BrickFactoryError(f"photo illisible : {path.name}") from error


def _open_heic(path: Path) -> Image.Image:
    """Format des iPhone : macOS sait le convertir, sans rien installer."""
    from PIL import Image, ImageOps

    sips = shutil.which("sips")
    if sips is None:
        raise BrickFactoryError(f"{path.name} : format HEIC lu seulement sur Mac, donner un JPEG")
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "photo.jpg"
        command = [sips, "-s", "format", "jpeg", str(path.resolve()), "--out", str(out)]
        done = subprocess.run(command, capture_output=True, check=False, timeout=60)
        if done.returncode or not out.is_file():
            raise BrickFactoryError(f"photo illisible : {path.name}")
        with Image.open(out) as source:
            return ImageOps.exif_transpose(source).convert("RGB")


def check_photos(paths: Sequence[Path]) -> tuple[list[PhotoCheck], Image.Image]:
    """Contrôle des photos, dans l'ordre donné, et planche numérotée pour les regarder."""
    if not 1 <= len(paths) <= MAX_PHOTOS:
        raise BrickFactoryError(f"donner de 1 à {MAX_PHOTOS} photos")
    checks, thumbs = [], []
    for number, path in enumerate(paths, start=1):
        image = open_photo(path)
        checks.append(_measure(number, path.name, image))
        thumbs.append(_on_white(image, 480))
    return checks, _sheet(thumbs)


def best_photo(checks: Sequence[PhotoCheck]) -> PhotoCheck:
    """Meilleure note ; à égalité, la première donnée."""
    return max(checks, key=lambda c: (c.score, -c.number))


def _measure(number: int, name: str, image: Image.Image) -> PhotoCheck:
    import numpy as np

    small = _on_white(image, _MEASURE_PX)
    grey = np.asarray(small.convert("L"), dtype=float)
    inner = grey[1:-1, 1:-1]
    detail = grey[:-2, 1:-1] + grey[2:, 1:-1] + grey[1:-1, :-2] + grey[1:-1, 2:] - 4 * inner
    # Le centile écarte le fond uni : un petit objet net sur une table blanche reste net.
    sharpness = float(np.percentile(np.abs(detail), 98)) if detail.size else 0.0
    score, notes = 1.0, []
    if sharpness < 5:
        score -= 0.4
        notes.append("floue")
    elif sharpness < 12:
        score -= 0.15
        notes.append("un peu floue")
    if min(image.size) < 512:
        score -= 0.25
        notes.append(f"petite ({image.width} × {image.height} pixels)")
    if image.mode != "RGBA":
        middle = float(np.median(grey))
        if middle < 50:
            score -= 0.2
            notes.append("trop sombre")
        elif float((grey > 252).mean()) > 0.35 and middle > 252:
            notes.append("fond très clair")
        band = max(2, min(grey.shape) // 20)
        rgb = np.asarray(small.convert("RGB"), dtype=float)
        border = np.concatenate(
            [
                rgb[:band].reshape(-1, 3),
                rgb[-band:].reshape(-1, 3),
                rgb[:, :band].reshape(-1, 3),
                rgb[:, -band:].reshape(-1, 3),
            ]
        )
        spread = float(np.abs(border - np.median(border, axis=0)).mean())
        if spread > 40:
            score -= 0.15
            notes.append("fond chargé ou objet coupé")
    return PhotoCheck(
        number=number,
        name=name,
        width=image.width,
        height=image.height,
        sharpness=round(sharpness, 1),
        score=round(max(score, 0.0), 2),
        notes=notes,
    )


def prepare(path: Path, out: Path, crop: Crop | None = None) -> Path:
    """Écrit la copie à envoyer (PNG) : redressée, recadrée, réduite, sans donnée cachée."""
    from PIL import Image

    image = open_photo(path)
    if crop is not None:
        left, top, right, bottom = crop
        if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
            raise BrickFactoryError(
                "crop : donner gauche, haut, droite, bas entre 0 et 1, par exemple 0.2 0.1 0.8 0.9"
            )
        w, h = image.size
        image = image.crop((round(left * w), round(top * h), round(right * w), round(bottom * h)))
    if min(image.size) < 64:
        raise BrickFactoryError(f"{path.name} : image trop petite")
    image.thumbnail((SENT_PX, SENT_PX), Image.Resampling.LANCZOS)
    clean = Image.new(image.mode, image.size)
    clean.paste(image)
    clean.save(out, "PNG")
    return out


def _on_white(image: Image.Image, size: int) -> Image.Image:
    from PIL import Image

    small = image.copy()
    small.thumbnail((size, size), Image.Resampling.LANCZOS)
    if small.mode != "RGBA":
        return small
    flat = Image.new("RGB", small.size, "white")
    flat.paste(small, mask=small.getchannel("A"))
    return flat


def _sheet(thumbs: Sequence[Image.Image]) -> Image.Image:
    """Vignettes numérotées, quatre par ligne."""
    from PIL import Image, ImageDraw, ImageFont

    cell = 320
    columns = min(4, len(thumbs))
    rows = -(-len(thumbs) // columns)
    sheet = Image.new("RGB", (columns * cell, rows * cell), "#D8D8D8")
    draw, font = ImageDraw.Draw(sheet), ImageFont.load_default(28)
    for n, thumb in enumerate(thumbs):
        thumb.thumbnail((cell - 8, cell - 8))
        x, y = n % columns * cell, n // columns * cell
        sheet.paste(thumb, (x + (cell - thumb.width) // 2, y + (cell - thumb.height) // 2))
        draw.rectangle((x + 6, y + 6, x + 48, y + 44), fill="#FFD500")
        draw.text((x + 27, y + 25), str(n + 1), fill="black", font=font, anchor="mm")
    return sheet
