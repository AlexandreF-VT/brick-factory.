"""Photos des sets que Rebrickable n'a pas : BrickLink, puis Brickset, puis Claude.

Une photo est rangée chez eux sous le numéro du set, suffixe compris : pas de recherche par
nom, qui montrerait un autre set. L'adresse trouvée est gardée, l'absence aussi (30 jours).
"""

from __future__ import annotations

import io
import time
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from functools import lru_cache

import httpx

from brick_factory.config import Settings
from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.sources import manuals, notice_links
from brick_factory.sources.rebrickable_catalog import SetInfo, box_number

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
    """Numéro → (adresse ou vide, date du contrôle)."""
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
    return not url and datetime.fromisoformat(at) < notice_links._now() - RETRY


def find(settings: Settings, info: SetInfo) -> bytes:
    """Photo d'un set, cherchée si besoin."""
    found = known(settings).get(info.number)
    if found is not None and found[0]:
        data = fetch(found[0])
        if data is not None:
            return as_jpeg(data)
    elif not _is_due(found):
        raise NotFoundError("pas de photo de ce set sur les sites connus")
    for place in _PLACES:
        url = place.format(number=info.number, short=box_number(info.number))
        data = fetch(url)
        if data is not None:
            photo = as_jpeg(data)
            _put(settings, info.number, url)
            return photo
    _put(settings, info.number, "")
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
    left = [s for s in sets if not has_photo(s) and s.number in seen and not seen[s.number][0]]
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
