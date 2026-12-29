"""Tous les sets LEGO du catalogue : photo, fiche, et où en est leur notice."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import httpx

from brick_factory.config import Settings
from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.sources import employee_gifts, manuals, notice_links, set_photos
from brick_factory.sources.notice_links import Link, State
from brick_factory.sources.rebrickable_catalog import Catalog, SetInfo, box_number, set_number

Sort = Literal["recent", "old", "parts", "name"]
Size = Literal["small", "large"]

_SORTS: dict[Sort, Callable[[SetInfo], Any]] = {
    "recent": lambda s: -s.year,
    "old": lambda s: s.year,
    "parts": lambda s: -s.parts,
    "name": lambda s: _plain(s.name),
}


@dataclass(frozen=True, slots=True)
class Shelf:
    """Le catalogue en mémoire, relu seulement quand il a été retéléchargé."""

    sets: tuple[SetInfo, ...]
    by_number: dict[str, SetInfo]
    texts: tuple[str, ...]
    shared: frozenset[str]
    """Numéros de boîte donnés à plusieurs sets de noms différents."""


@lru_cache(maxsize=1)
def _read(path: Path, catalog: Catalog) -> Shelf:
    sets = tuple(catalog.all_sets())
    names: dict[str, set[str]] = {}
    for info in sets:
        names.setdefault(box_number(info.number), set()).add(info.name)
    return Shelf(
        sets,
        {s.number: s for s in sets},
        tuple(_text(s) for s in sets),
        frozenset(number for number, found in names.items() if len(found) > 1),
    )


def _text(info: SetInfo) -> str:
    """Ce que la recherche regarde."""
    extra = f" {employee_gifts.WORDS}" if employee_gifts.is_gift(info) else ""
    return f"{info.number} {_plain(info.name)} {_plain(info.theme)}{extra}"


@lru_cache(maxsize=1)
def _catalog() -> Catalog:
    return Catalog()


def shelf() -> Shelf:
    catalog = _catalog()
    return _read(catalog.snapshot()[0], catalog)


def _plain(text: str) -> str:
    """Sans majuscules ni accents : « pokemon » trouve « Pokémon »."""
    letters = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in letters if not unicodedata.combining(c))


@dataclass(frozen=True, slots=True)
class Query:
    text: str = ""
    theme: str = ""
    """Thème Rebrickable, ou :data:`employee_gifts.NAME`."""
    decade: int | None = None
    notice: State | None = None
    everything: bool = False
    """Livres et objets dérivés compris."""
    sort: Sort = "recent"


def browse(settings: Settings, query: Query, offset: int = 0, limit: int = 60) -> dict[str, Any]:
    """Une page de sets, et combien il y en a dans chaque état de notice."""
    found = shelf()
    links, here = notice_links.links(settings), notice_links.downloaded(settings)
    words = _plain(query.text).split()
    kept: list[tuple[SetInfo, State]] = []
    for info, text in zip(found.sets, found.texts, strict=True):
        if not query.everything and not notice_links.is_built(info):
            continue
        if query.theme and not _in_theme(info, query.theme):
            continue
        if query.decade is not None and info.year // 10 * 10 != query.decade:
            continue
        if not all(word in text for word in words):
            continue
        kept.append((info, _state(info, links, here)))
    counts = Counter(state for _, state in kept)
    if query.notice is not None:
        kept = [row for row in kept if row[1] is query.notice]
    exact = re.sub(r"\s", "", query.text)
    order = _SORTS[query.sort]
    # Le numéro tapé passe devant les sets dont le nom ou le numéro le contient.
    kept.sort(key=lambda row: (box_number(row[0].number) != exact, order(row[0])))
    return {
        "total": len(kept),
        "counts": counts,
        "sets": [entry(settings, info, links) for info, _ in kept[offset : offset + limit]],
    }


def _in_theme(info: SetInfo, theme: str) -> bool:
    if theme == employee_gifts.NAME:
        return employee_gifts.is_gift(info)
    return info.theme.partition(" > ")[0] == theme


def _state(info: SetInfo, links: dict[str, Link], here: set[str]) -> State:
    if info.number in here:
        return State.FOUND
    return notice_links.state(info, links.get(box_number(info.number)))


def one(settings: Settings, number: str) -> SetInfo:
    known = shelf().by_number
    info = known.get(number) or known.get(set_number(number))
    if info is None:
        raise NotFoundError(f"set inconnu du catalogue : {number}")
    return info


def entry(
    settings: Settings, info: SetInfo, links: dict[str, Link] | None = None
) -> dict[str, Any]:
    links = notice_links.links(settings) if links is None else links
    link = links.get(box_number(info.number)) or Link()
    manual = manuals.saved(settings, info.number)
    files: list[str] = []
    if manual is not None:
        link = Link(manual.source, manual.page, manual.title)
        if manuals.is_complete(settings, manual):
            count = len(manual.booklets)
            files = [f"/api/manuals/{manual.set_number}/{n + 1}" for n in range(count)]
    known = link if link.page or link.attempts else None
    return {
        "number": info.number,
        "name": info.name,
        "year": info.year,
        "theme": info.theme,
        "parts": info.parts,
        "url": info.url,
        "gift": employee_gifts.is_gift(info),
        "notice": {
            "state": notice_links.state(info, known),
            "source": link.source,
            "page": link.page,
            "model": link.page.startswith("https://library.ldraw.org/"),
            "next_at": link.next_at or None,
            "files": files,
            "downloading": manuals.is_running(settings, info.number),
            "doubt": _doubt(info, link),
        },
    }


def _doubt(info: SetInfo, link: Link) -> bool:
    """Ce numéro a servi à plusieurs sets, et rien ne dit que la notice est celle-ci."""
    if not link.page or box_number(info.number) not in shelf().shared:
        return False
    if info.theme.startswith("Collectible Minifigures"):
        return False  # une seule notice pour toute la série
    return not notice_links.words(link.title) & notice_links.words(info.name)


def overview(settings: Settings) -> dict[str, Any]:
    """Ce que la page affiche une fois : choix des filtres, état de la recherche."""
    sets = shelf().sets
    themes = Counter(s.theme.partition(" > ")[0] for s in sets)
    return {
        "total": len(sets),
        "collections": [employee_gifts.NAME] if any(map(employee_gifts.is_gift, sets)) else [],
        "themes": sorted(themes, key=_plain),
        "decades": sorted({s.year // 10 * 10 for s in sets}, reverse=True),
        **progress(settings),
    }


def progress(settings: Settings) -> dict[str, Any]:
    return {
        "running": notice_links.is_running(settings),
        "paused": notice_links.is_paused(settings),
    }


def for_claude(settings: Settings, limit: int) -> dict[str, Any]:
    """Sets que les recherches automatiques n'ont pas trouvés, à chercher sur le web."""
    found = browse(settings, Query(notice=State.CLAUDE), limit=limit)
    keys = ("number", "name", "year", "theme", "url")
    return {
        "left": found["total"],
        "counts": {str(state): count for state, count in found["counts"].items()},
        **progress(settings),
        "sets": [{key: row[key] for key in keys} for row in found["sets"]],
    }


def start_search(settings: Settings) -> bool:
    return notice_links.start(settings, shelf().sets)


def search_now(settings: Settings, number: str) -> dict[str, Any]:
    """Recherche poussée d'un seul set, sans attendre son tour."""
    info = one(settings, number)
    try:
        notice_links.push(settings, info)
    except (httpx.HTTPError, ValueError, KeyError) as error:
        raise BrickFactoryError(f"site injoignable, réessayer plus tard ({error})") from error
    return entry(settings, info)


def picture(settings: Settings, number: str, size: Size) -> Path:
    """Photo du set, gardée sur le Mac après le premier affichage."""
    info = one(settings, number)
    folder = settings.cache_dir / "sets"
    if set_photos.has_photo(info):
        name = info.image.removeprefix(set_photos.REBRICKABLE)
        url = (
            info.image if size == "large" else f"{set_photos.REBRICKABLE}thumbs/{name}/600x450p.jpg"
        )
        path = folder / size / re.sub(r"[^\w.-]", "_", name)
    else:
        url = ""
        path = folder / "ailleurs" / f"{re.sub(r'[^\w.-]', '_', info.number)}.jpg"
    if path.is_file():
        return path
    try:
        if url:
            data = set_photos.fetch(url)
        else:
            data = set_photos.find(settings, info, lambda: _catalog().contents(info.number))
    except httpx.HTTPError as error:
        raise BrickFactoryError(f"photo inaccessible ({error})") from error
    if data is None:
        raise NotFoundError("photo retirée de Rebrickable")
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_name(f".{path.name}.{id(data)}")
    draft.write_bytes(data)
    draft.replace(path)
    return path


def add_photo(settings: Settings, number: str, url: str) -> SetInfo:
    """Photo trouvée par Claude pour un set qui n'en a pas."""
    info = one(settings, number)
    if set_photos.has_photo(info):
        raise BrickFactoryError("ce set a déjà sa photo Rebrickable")
    set_photos.record(settings, info, url)
    (settings.cache_dir / "sets" / "ailleurs" / f"{info.number}.jpg").unlink(missing_ok=True)
    picture(settings, info.number, "large")
    return info


def find_photos(settings: Settings, say: Callable[[str], None], **options: float) -> int:
    return set_photos.sweep(
        settings,
        shelf().sets,
        lambda info: picture(settings, info.number, "large"),
        say=say,
        **options,
    )


def without_photo(settings: Settings, limit: int) -> dict[str, Any]:
    """Pour Claude : sets dont aucun site connu n'a la photo."""
    left = set_photos.missing(settings, shelf().sets)
    return {
        "left": len(left),
        "sets": [
            {"number": s.number, "name": s.name, "year": s.year, "theme": s.theme, "url": s.url}
            for s in left[:limit]
        ],
    }
