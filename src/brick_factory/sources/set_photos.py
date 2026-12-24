"""Photos des sets que Rebrickable n'a pas.

D'abord BrickLink et Brickset, où une photo est rangée sous le numéro du set, suffixe compris :
pas de recherche par nom, qui montrerait un autre set. Ensuite une planche des photos du
contenu du set, marquée comme telle. Enfin Claude. L'absence est gardée 30 jours.
"""

from __future__ import annotations

import io
import math
import time
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from functools import lru_cache

import httpx

from brick_factory.config import Settings
from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.sources import manuals, notice_links
from brick_factory.sources.rebrickable_catalog import Item, SetInfo, box_number

REBRICKABLE = "https://cdn.rebrickable.com/media/"
RETRY = timedelta(days=30)
PAUSE_S = 0.5
_MAX_FAILURES = 3
_MAX_PIXELS = 60_000_000

#: Sets, objets dérivés et livres ont chacun leur rayon chez BrickLink.
_PLACES = (
    "https://img.bricklink.com/ItemImage/SN/0/{number}.png",
    "https://img.bricklink.com/ItemImage/GN/0/{short}.png",
    "https://img.bricklink.com/ItemImage/BN/0/{short}.png",
    "https://images.brickset.com/sets/images/{number}.jpg",
)

#: Objets rangés chez BrickLink sous un autre numéro, reconnus à l'œil un par un.
_BRICKLINK = {
    "3096-1": "GN/0/03096",
    "3115-2": "GN/0/P3115",
    "3116-2": "GN/0/P3116",
    "3701-2": "GN/0/P3701",
    "4950002-1": "GN/0/4950002-1",
    "5007417-1": "SN/0/5007378-8",
    "5057-2": "GN/0/05057",
    "6102-2": "GN/0/P6102",
    "6201-2": "GN/0/P6201",
    "6476262-1": "PN/1/87079pb1312",
    "6476264-1": "PN/1/87079pb1308",
    "6476265-1": "PN/1/87079pb1311",
    "6537472-1": "PN/1/87079pb1505",
    "6543091-1": "PN/1/87079pb1592",
    "6571743-1": "PN/1/87079pb1655",
    "6577678-1": "PN/1/6179pb275",
    "6596088-1": "PN/1/87079pb1548",
    "81055-1": "GN/0/81055a",
    "81057-1": "GN/0/81057a",
    "852449-1": "GN/0/4541569",
    "94646-1": "GN/0/Monkiepin1",
    "96814-3": "GN/0/coinjay",
    "96814-5": "GN/0/coinlloyd",
    "96814-7": "GN/0/coinmasterwu",
    "5702011900076-1": "GN/0/922705",
    "HANGER-1": "GN/0/clotheshanger01",
    "HANGER-2": "GN/0/clotheshanger02",
    "LPLGRGY-1": "GN/0/LP-LG-RGY",
    "Maine-1": "GN/0/pin268",
    "STICKERS-1": "GN/0/81055b",
    "STICKERS-2": "GN/0/81057c",
    "WATCH-3": "GN/0/wufovoyager",
}
_BY_HAND = {
    number: f"https://img.bricklink.com/ItemImage/{place}.png"
    for number, place in _BRICKLINK.items()
} | {
    f"{isbn}-1": f"https://books.google.com/books/content?vid=ISBN{isbn}&printsec=frontcover&img=1&zoom=1"
    for isbn in ("9780545093361", "9780545162098")
}

#: À la place d'une adresse. Une adresse vide vient de la 1.5.0, qui cherchait moins loin.
_CONTENTS = "contenu"
_NOWHERE = "aucune"

_CELL = 250
_MAX_CELLS = 24

_SCHEMA = """
CREATE TABLE IF NOT EXISTS photos (
    number TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    checked_at TEXT NOT NULL
);
"""


def has_photo(info: SetInfo) -> bool:
    """Rebrickable a sa photo."""
    return info.image.startswith(REBRICKABLE)


@lru_cache(maxsize=1)
def _client(_transport: object) -> httpx.Client:
    """Connexion gardée ouverte : une page demande des dizaines de photos."""
    return manuals._client()


def fetch(url: str) -> bytes | None:
    """Image à cette adresse, ``None`` si le site ne l'a pas."""
    response = _client(manuals._transport()).get(url)
    if response.status_code == 404:
        return None
    response.raise_for_status()
    if not response.headers.get("content-type", "").startswith("image/"):
        raise BrickFactoryError("photo inaccessible : ce n'est pas une image")
    return response.content


def as_jpeg(data: bytes) -> bytes:
    """Photo d'un site quelconque, redessinée en JPEG sur fond blanc."""
    from PIL import Image, UnidentifiedImageError

    try:
        image = Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP", "GIF"))
        if image.width * image.height > _MAX_PIXELS:
            raise BrickFactoryError("photo trop grande")
        layer = image.convert("RGBA")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
        raise BrickFactoryError("photo illisible") from error
    page = Image.new("RGB", layer.size, "white")
    page.paste(layer, mask=layer)
    out = io.BytesIO()
    page.save(out, "JPEG", quality=92)
    return out.getvalue()


def known(settings: Settings) -> dict[str, tuple[str, str]]:
    """Numéro → (adresse, ``_CONTENTS`` ou ``_NOWHERE``, date du contrôle)."""
    with notice_links._db(settings) as db:
        db.executescript(_SCHEMA)
        return {number: (url, at) for number, url, at in db.execute("SELECT * FROM photos")}


def _put(settings: Settings, number: str, url: str) -> None:
    with notice_links._db(settings) as db:
        db.executescript(_SCHEMA)
        at = notice_links._iso(notice_links._now())
        db.execute("INSERT OR REPLACE INTO photos VALUES (?, ?, ?)", (number, url, at))


def _is_due(found: tuple[str, str] | None) -> bool:
    if found is None:
        return True
    url, at = found
    return not url or (url == _NOWHERE and datetime.fromisoformat(at) < notice_links._now() - RETRY)


def sheet(items: Sequence[Item]) -> bytes | None:
    """Planche des photos du contenu d'un set, ``None`` s'il en manque plus de la moitié."""
    from PIL import Image, ImageDraw, ImageFont

    seen = [item for item in items if item.image.startswith(REBRICKABLE)]
    if 2 * len(seen) < len(items):
        return None
    cells: list[tuple[Item, Image.Image]] = []
    for item in seen[:_MAX_CELLS]:
        name = item.image.removeprefix(REBRICKABLE)
        # Une photo seule est montrée en entier.
        alone = len(seen) == 1
        data = fetch(item.image if alone else f"{REBRICKABLE}thumbs/{name}/250x250p.jpg")
        if data is not None:
            cells.append((item, Image.open(io.BytesIO(as_jpeg(data)))))
    if not cells:
        return None
    cell = _CELL if len(cells) > 1 else 2 * _CELL
    columns = math.ceil(math.sqrt(len(cells)))
    rows = math.ceil(len(cells) / columns)
    width, step = max(columns * cell, 2 * _CELL), cell + 30
    page = Image.new("RGB", (width, rows * step + 40), "white")
    draw = ImageDraw.Draw(page)
    font = ImageFont.load_default(20)
    left = (width - columns * cell) // 2
    for rank, (item, photo) in enumerate(cells):
        photo.thumbnail((cell - 20, cell - 20))
        x, y = left + rank % columns * cell, rank // columns * step
        page.paste(photo, (x + (cell - photo.width) // 2, y + (cell - photo.height) // 2))
        if item.quantity > 1:
            draw.text((x + cell // 2, y + cell), f"x {item.quantity}", "black", font, "ma")
    others = len(items) - len(cells)
    note = f"Contenu du set, et {others} de plus" if others else "Contenu du set"
    draw.text((width // 2, page.height - 32), note, "black", font, "ma")
    out = io.BytesIO()
    page.save(out, "JPEG", quality=92)
    return out.getvalue()


def find(settings: Settings, info: SetInfo, contents: Callable[[], Sequence[Item]]) -> bytes:
    """Photo d'un set, cherchée si besoin."""
    found = known(settings).get(info.number)
    if not _is_due(found):
        assert found is not None
        if found[0] == _NOWHERE:
            raise NotFoundError("pas de photo de ce set sur les sites connus")
        data = None if found[0] == _CONTENTS else fetch(found[0])
        if data is not None:
            return as_jpeg(data)
    places = [_BY_HAND[info.number]] if info.number in _BY_HAND else []
    places += [p.format(number=info.number, short=box_number(info.number)) for p in _PLACES]
    for url in places:
        data = fetch(url)
        if data is not None:
            photo = as_jpeg(data)
            _put(settings, info.number, url)
            return photo
    board = sheet(contents())
    _put(settings, info.number, _NOWHERE if board is None else _CONTENTS)
    if board is not None:
        return board
    raise NotFoundError("pas de photo de ce set sur les sites connus")


def record(settings: Settings, info: SetInfo, url: str) -> None:
    """Garde une photo trouvée par Claude, après avoir vérifié que c'est une image."""
    try:
        data = fetch(url)
    except (httpx.HTTPError, httpx.InvalidURL) as error:
        raise BrickFactoryError(f"photo inaccessible ({error})") from error
    if data is None:
        raise BrickFactoryError("il n'y a pas d'image à cette adresse")
    as_jpeg(data)
    _put(settings, info.number, url)


def missing(settings: Settings, sets: Sequence[SetInfo]) -> list[SetInfo]:
    """Sets cherchés partout sans succès, les sets à construire d'abord."""
    seen = known(settings)
    left = [s for s in sets if not has_photo(s) and seen.get(s.number, ("",))[0] == _NOWHERE]
    return sorted(left, key=lambda s: not notice_links.is_built(s))


def sweep(
    settings: Settings,
    sets: Sequence[SetInfo],
    keep: Callable[[SetInfo], object],
    *,
    pause: float = PAUSE_S,
    say: Callable[[str], None] = lambda _: None,
) -> int:
    """Cherche les photos qui manquent. ``keep`` en range une et lève une erreur sans elle."""
    seen = known(settings)
    todo = [s for s in sets if not has_photo(s) and _is_due(seen.get(s.number))]
    found = failures = 0
    for info in todo:
        if notice_links.is_paused(settings):
            break
        try:
            keep(info)
        except NotFoundError:
            failures = 0
        except BrickFactoryError as error:
            failures += 1
            if failures >= _MAX_FAILURES:
                say(f"Photos : reprise plus tard ({error})")
                break
        else:
            failures = 0
            found += 1
        time.sleep(pause)
    if todo:
        say(f"Photos : {found} trouvées sur {len(todo)} cherchées")
    return found
