"""Fiche « vitrine » d'une création : une grande image, un résumé et ses chiffres.

La même fiche existe en page de l'app et en image PNG, à garder ou à envoyer.
"""

from __future__ import annotations

import hashlib
from functools import cache
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING, Any

from brick_factory import shapes
from brick_factory.errors import BrickFactoryError
from brick_factory.fabrication import build as fabrication
from brick_factory.guide import library as shelves
from brick_factory.guide.pictures import LARGE, picture
from brick_factory.guide.tags import all_tags
from brick_factory.instructions import build as notices
from brick_factory.project.model import BrickModel
from brick_factory.project.store import Store, Version
from brick_factory.sources.ldraw_geometry import LDrawLibrary, OverlayLibrary

if TYPE_CHECKING:
    from PIL import Image, ImageDraw, ImageFont

MAX_TEXT = 610
#: Rectangle d'or, comme les cadres de l'app.
WIDTH, HEIGHT = 1597, 987
_FONT = Path(__file__).with_name("fonts") / "Rubik.ttf"
_PAGE, _BOX, _EDGE, _INK, _SOFT = "#edf3f8", "#ffffff", "#b7c8d5", "#1d2b36", "#536877"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS project_stories (
    project_id TEXT PRIMARY KEY,
    text TEXT NOT NULL
);
"""


def story(store: Store, project: str) -> str:
    """Résumé écrit par Alexandre ou par Claude, vide s'il n'y en a pas."""
    with store._db() as db:
        db.executescript(_SCHEMA)
        row = db.execute(
            "SELECT text FROM project_stories WHERE project_id = ?", (project,)
        ).fetchone()
    return str(row["text"]) if row else ""


def set_story(store: Store, project: str, text: str) -> str:
    found, clean = store.project(project), " ".join(text.split())
    if len(clean) > MAX_TEXT:
        raise BrickFactoryError(f"résumé trop long ({MAX_TEXT} caractères au plus)")
    with store._db() as db:
        db.executescript(_SCHEMA)
        db.execute("DELETE FROM project_stories WHERE project_id = ?", (found.id,))
        if clean:
            db.execute("INSERT INTO project_stories VALUES (?, ?)", (found.id, clean))
        store._log(db, "story_set", project=found.id)
    return clean


def describe(store: Store, project: str, library: LDrawLibrary | None) -> dict[str, Any]:
    """Contenu de la fiche, sur la dernière version du projet."""
    found = store.project(project)
    version = store.version(found.id)
    url = f"/api/projects/{found.id}/versions/{version.number}"
    card: dict[str, Any] = {
        "id": found.id,
        "name": shapes.name_of(found),
        "version": version.number,
        "shape": shapes.is_shape(store, version),
        "created_at": found.created_at,
        "built_at": shelves.built_projects(store).get(found.id),
        "tags": all_tags(store).get(found.id, []),
        "story": story(store, found.id),
        "colors": [],
        "facts": [],
        "picture": f"{url}/picture.png?large=true",
        "poster": f"/api/projects/{found.id}/poster.png",
        "notice": None,
    }
    size: tuple[float, float, float] | None
    facts: list[tuple[str, str]] = []
    if card["shape"]:
        size = shapes.recipe(store, version).size_mm
    else:
        model = store.load_model(version)
        bom = model.bom()
        size = _size_mm(model, library)
        facts = [("Pièces", _number(len(model.bricks))), ("Sortes", _number(_kinds(bom)))]
        card["colors"] = _colors(bom)
        notice = notices.load(store, version)
        if notice is not None:
            card["notice"] = f"{url}/instructions.pdf"
            facts.append(("Étapes", _number(notice.steps)))
    if size is not None:
        sides = " × ".join(f"{side / 10:.1f}" for side in size)
        facts.append(("Taille", f"{sides} cm".replace(".", ",")))
    plan = fabrication.load(store, version)
    if plan is not None and plan.plates:
        facts.append(("Plateaux", _number(len(plan.plates))))
        sliced = [p.sliced for p in plan.plates if p.sliced is not None]
        if len(sliced) == len(plan.plates):
            facts.append(("Impression", fabrication.duration(sum(s.seconds for s in sliced))))
            facts.append(("Filament", f"{_number(round(sum(s.grams for s in sliced)))} g"))
    card["facts"] = [{"label": label, "value": value} for label, value in facts]
    return card


def _number(value: int) -> str:
    return f"{value:,}".replace(",", " ")


def _kinds(bom: list[dict[str, Any]]) -> int:
    return len({row["part"] for row in bom})


def _colors(bom: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Pièces par couleur, la plus présente d'abord."""
    colors: dict[int, dict[str, Any]] = {}
    for row in bom:
        entry = colors.setdefault(
            row["color_code"], {"name": row["color"], "value": row["color_value"], "count": 0}
        )
        entry["count"] += row["count"]
    return sorted(colors.values(), key=lambda c: (-c["count"], c["name"]))


def _size_mm(model: BrickModel, library: LDrawLibrary | None) -> tuple[float, float, float] | None:
    """Largeur, profondeur, hauteur du modèle monté, tenons du dessus compris."""
    if library is None:
        return None
    import numpy as np

    from brick_factory.instructions.structure import matrices
    from brick_factory.parts.nominal import LDU_MM

    source = OverlayLibrary(library, model.embedded) if model.embedded else library

    @cache
    def corners(ldraw_id: str) -> Any:
        """Coins de l'encombrement, dans le repère redressé (Z vers le haut)."""
        points = source.points(ldraw_id)
        if points.size == 0:
            return None
        low, high = points.min(axis=0), points.max(axis=0)
        box = np.array(list(product(*zip(low, high, strict=True))))
        return np.column_stack([box[:, 0], box[:, 2], -box[:, 1], np.ones(8)])

    placed = [
        (matrix @ box.T)[:3]
        for brick, matrix in zip(model.bricks, matrices(model, library), strict=True)
        if (box := corners(brick.ldraw_id)) is not None
    ]
    if not placed:
        return None
    cloud = np.concatenate(placed, axis=1)
    width, depth, height = (cloud.max(axis=1) - cloud.min(axis=1)) * LDU_MM
    return float(width), float(depth), float(height)


# --- Image à garder ----------------------------------------------------------------------


def poster(store: Store, project: str, library: LDrawLibrary | None) -> Path:
    """Fiche en une image PNG, refaite seulement quand son contenu change."""
    card = describe(store, project, library)
    version = store.version(card["id"])
    drawn = picture(store, version, library, LARGE)
    mark = hashlib.sha256(repr((drawn.name, card)).encode()).hexdigest()[:12]
    path = store.settings.cache_dir / "vitrines" / f"{card['id']}-{mark}.png"
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        for old in path.parent.glob(f"{card['id']}-{'?' * 12}.png"):
            old.unlink(missing_ok=True)
        draft = path.with_name(f".{path.name}.tmp")
        _draw(card, drawn).save(draft, "PNG")
        draft.replace(path)
    return path


def poster_name(version: Version) -> str:
    return f"{version.project_id}-vitrine.png"


def _font(size: int, weight: int = 400) -> ImageFont.FreeTypeFont:
    from PIL import ImageFont

    font = ImageFont.truetype(str(_FONT), size)
    font.set_variation_by_axes([weight])
    return font


def _draw(card: dict[str, Any], drawn: Path) -> Image.Image:
    from PIL import Image, ImageDraw

    sheet = Image.new("RGB", (WIDTH, HEIGHT), _PAGE)
    pen = ImageDraw.Draw(sheet)
    # Cadre blanc à gauche (987 de large), texte à droite.
    frame = (34, 34, 34 + 953, HEIGHT - 34)
    pen.rounded_rectangle(frame, 21, fill=_BOX, outline=_EDGE, width=2)
    with Image.open(drawn) as opened:
        model = opened.convert("RGBA")
    model = model.crop(model.getbbox() or (0, 0, *model.size))
    room = (frame[2] - frame[0] - 110, frame[3] - frame[1] - 110)
    ratio = min(room[0] / model.width, room[1] / model.height)
    model = model.resize(
        (max(1, round(model.width * ratio)), max(1, round(model.height * ratio))),
        Image.Resampling.LANCZOS,
    )
    middle = ((frame[0] + frame[2]) // 2, (frame[1] + frame[3]) // 2)
    sheet.paste(model, (middle[0] - model.width // 2, middle[1] - model.height // 2), model)

    x, y, width = frame[2] + 34, 55, WIDTH - frame[2] - 68
    y = _paragraph(pen, card["name"], (x, y), width, _font(55, 650), _INK, 62, 3) + 21
    if card["story"]:
        y = _paragraph(pen, card["story"], (x, y), width, _font(24), _INK, 34, 9) + 21
    if card["tags"]:
        tags = "  ·  ".join(card["tags"])
        y = _paragraph(pen, tags, (x, y), width, _font(21, 500), _SOFT, 30, 2) + 21
    for fact in card["facts"]:
        pen.line((x, y, x + width, y), fill=_EDGE, width=1)
        pen.text((x, y + 13), fact["label"], font=_font(24), fill=_SOFT)
        pen.text((x + width, y + 13), fact["value"], font=_font(24, 600), fill=_INK, anchor="ra")
        y += 55
    _swatches(pen, card["colors"], (x, HEIGHT - 34 - 34), width)
    return sheet


def _swatches(
    pen: ImageDraw.ImageDraw, colors: list[dict[str, Any]], corner: tuple[int, int], width: int
) -> None:
    """Une pastille par couleur, autant que la largeur en contient."""
    x, y = corner
    for n, color in enumerate(colors[: (width + 8) // 42]):
        left = x + n * 42
        pen.ellipse((left, y, left + 34, y + 34), fill=color["value"], outline=_SOFT, width=1)


def _paragraph(
    pen: ImageDraw.ImageDraw,
    text: str,
    corner: tuple[int, int],
    width: int,
    font: ImageFont.FreeTypeFont,
    fill: str,
    leading: int,
    most: int,
) -> int:
    """Écrit un texte à la ligne, coupé après ``most`` lignes ; renvoie le bas du bloc."""
    x, y = corner
    lines = _wrapped(text, width, font)
    if len(lines) > most:
        last = lines[most - 1]
        while last and font.getlength(f"{last}…") > width:
            last = last[:-1]
        lines = [*lines[: most - 1], f"{last.rstrip()}…"]
    for line in lines:
        pen.text((x, y), line, font=font, fill=fill)
        y += leading
    return y


def _wrapped(text: str, width: int, font: ImageFont.FreeTypeFont) -> list[str]:
    lines = [""]
    for word in text.split():
        longer = f"{lines[-1]} {word}".strip()
        if font.getlength(longer) <= width:
            lines[-1] = longer
            continue
        if lines[-1]:
            lines.append("")
        while font.getlength(word) > width:  # mot plus long que la ligne
            cut = next(n for n in range(len(word), 0, -1) if font.getlength(word[:n]) <= width)
            lines[-1], word = word[:cut], word[cut:]
            lines.append("")
        lines[-1] = word
    return lines
