"""Lien vers la notice de chaque set du catalogue, et mise en attente quand il n'y en a pas.

1. Internet Archive donne d'un coup la liste de ses notices LEGO (environ 7 000 numéros).
2. Pour les autres, on regarde la page de LEGO, un set à la fois et lentement.
3. Rien : le set attend :data:`PATIENCE`, puis la recherche est poussée (LEGO de nouveau,
   Internet Archive par numéro, modèle 3D LDraw dont on sait calculer la notice).
4. Toujours rien : le set est proposé à Claude, qui cherche sur le web, et réessayé tous les
   :data:`LONG_PATIENCE`.

Seuls des liens sont gardés ici ; les PDF ne sont téléchargés qu'à la demande (``manuals``).
"""

from __future__ import annotations

import re
import sqlite3
import time
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from urllib.parse import quote

import httpx

from brick_factory.config import Settings
from brick_factory.errors import BrickFactoryError
from brick_factory.jobs import is_locked, last_line, launch
from brick_factory.sources import employee_gifts, manuals
from brick_factory.sources.rebrickable_catalog import Catalog, SetInfo, box_number

PATIENCE = timedelta(days=3)
LONG_PATIENCE = timedelta(days=30)
#: Les listes complètes (Internet Archive, Rebrickable) sont relues après ce délai.
INDEX_AGE = timedelta(days=7)
#: Pause entre deux sets, pour ne pas gêner les sites.
PAUSE_S = 3.0
#: LEGO n'a pas mis en ligne les notices plus anciennes.
LEGO_SINCE = 1996
#: Pas de notice à attendre : on ne cherche pas sans demande.
NOT_BUILT = frozenset({"Gear", "Books"})

OMR = "https://library.ldraw.org/library/omr/{number}.mpd"
_COLLECTIONS = " OR ".join(manuals._TRUSTED)
_CATALOGS = re.compile(r"catalog|katalog|magazine", re.I)
_MAX_FAILURES = 3

_SCHEMA = """
CREATE TABLE IF NOT EXISTS notices (
    number TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    page TEXT NOT NULL,
    title TEXT NOT NULL,
    attempts INTEGER NOT NULL,
    next_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class State(StrEnum):
    FOUND = "found"
    PENDING = "pending"
    """Pas encore cherchée."""
    WAITING = "waiting"
    """Rien au premier passage : la recherche sera poussée dans quelques jours."""
    CLAUDE = "claude"
    """Rien non plus en poussant : à chercher sur le web par Claude."""
    NONE = "none"
    """Livre ou objet dérivé : pas de notice à attendre."""


@dataclass(frozen=True, slots=True)
class Link:
    source: str = ""
    page: str = ""
    """Vide tant que rien n'est trouvé."""
    title: str = ""
    attempts: int = 0
    next_at: str = ""


def is_built(info: SetInfo) -> bool:
    return info.theme.partition(" > ")[0] not in NOT_BUILT


def state(info: SetInfo, link: Link | None) -> State:
    if link is not None and link.page:
        return State.FOUND
    if link is not None:
        return State.WAITING if link.attempts < 2 else State.CLAUDE
    return State.PENDING if is_built(info) else State.NONE


# --- Mémoire ------------------------------------------------------------------------------


@contextmanager
def _db(settings: Settings) -> Iterator[sqlite3.Connection]:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(settings.data_dir / "notices.sqlite", timeout=10)
    try:
        db.executescript(_SCHEMA)
        with db:
            yield db
    finally:
        db.close()


def links(settings: Settings) -> dict[str, Link]:
    """Tout ce qu'on sait, par numéro de boîte."""
    with _db(settings) as db:
        known = {number: Link(*rest) for number, *rest in db.execute("SELECT * FROM notices")}
    for number, (source, page) in employee_gifts.NOTICES.items():
        if number not in known or not known[number].page:
            known[number] = Link(source, page)
    return known


def _put(settings: Settings, rows: Iterable[tuple[str, Link]]) -> None:
    with _db(settings) as db:
        db.executemany(
            "INSERT OR REPLACE INTO notices VALUES (?, ?, ?, ?, ?, ?)",
            [(n, k.source, k.page, k.title, k.attempts, k.next_at) for n, k in rows],
        )


def _meta(settings: Settings, key: str) -> str:
    with _db(settings) as db:
        row = db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row[0] if row else ""


def _set_meta(settings: Settings, key: str, value: str) -> None:
    with _db(settings) as db:
        db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, value))


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")


def _is_old(stamp: str) -> bool:
    return not stamp or datetime.fromisoformat(stamp) < _now() - INDEX_AGE


def record(settings: Settings, number: str, page: str, source: str = "") -> Link:
    """Garde une page trouvée par Claude, quand le PDF lui-même ne se télécharge pas."""
    url = httpx.URL(page)
    if url.scheme not in ("http", "https") or not url.host:
        raise BrickFactoryError(f"adresse de page invalide : {page}")
    link = Link(source or url.host, page)
    _put(settings, [(box_number(number), link)])
    return link


# --- Recherche ----------------------------------------------------------------------------


def read_archive(settings: Settings, sets: Sequence[SetInfo]) -> int:
    """Relie d'un coup tous les sets présents dans la liste d'Internet Archive."""
    with manuals._client() as client:
        response = client.get(
            f"{manuals.ARCHIVE}/advancedsearch.php",
            params={
                "q": f"mediatype:texts AND (collection:({_COLLECTIONS})"
                " OR identifier:lego-building-instructions-* OR title:lego)",
                "fl[]": ["identifier", "title", "collection"],
                "rows": 20000,
                "output": "json",
            },
        )
    response.raise_for_status()
    items = response.json()["response"]["docs"]
    if not items:
        raise ValueError("liste vide")
    names: dict[str, set[str]] = {}
    for info in sets:
        names.setdefault(box_number(info.number), set()).update(words(info.name))
    known = links(settings)
    found: dict[str, Link] = {}
    for item in items:
        title = manuals._text(item.get("title", ""))
        number = _number(item["identifier"], title)
        if number is None or number not in names or number in found:
            continue
        trusted = set(manuals._TRUSTED) & set(manuals._list(item.get("collection")))
        if not trusted and not words(title) & names[number]:
            continue  # « LEGO 1995 … » : une année, un autre objet
        if number in known and known[number].page:
            continue
        page = f"{manuals.ARCHIVE}/details/{quote(item['identifier'])}"
        found[number] = Link("Internet Archive", page, title)
    _put(settings, found.items())
    _set_meta(settings, "archive_at", _iso(_now()))
    return len(found)


def words(text: str) -> set[str]:
    """Mots qui permettent de reconnaître un set dans un titre."""
    return set(re.findall(r"[a-z]{4,}", text.lower())) - {"lego", "with", "building"}


def _number(identifier: str, title: str) -> str | None:
    """Set d'un article : dans son identifiant, sinon en tête du titre."""
    match = re.fullmatch(r"lego-building-instructions-(\w+)", identifier)
    if match is None and not _CATALOGS.search(title):
        match = re.match(
            r"\W*(?:lego\W+)?(?:set\W+)?(\d{3,7})\b(?!\W*(?:pi[eè]ces|pcs))", title, re.I
        )
    return match[1] if match else None


def push(settings: Settings, info: SetInfo) -> Link:
    """Recherche poussée, tout de suite : LEGO, Internet Archive, puis modèle 3D LDraw."""
    number = info.number
    with manuals._client() as client:
        for search in (manuals._from_lego, manuals._from_archive):
            manual = search(client, number)
            if manual is not None and _is_about(manual, info):
                return _found(settings, number, Link(manual.source, manual.page, manual.title))
        page = OMR.format(number=quote(number))
        response = client.head(page)
        if response.is_success:
            return _found(settings, number, Link("modèle 3D LDraw", page))
        if response.status_code != 404:
            response.raise_for_status()
    return _missing(settings, number, attempts=2)


def _is_about(manual: manuals.Manual, info: SetInfo) -> bool:
    """Un titre libre doit citer le nom du set : son numéro peut être une année."""
    if not manual.title or "/lego-building-instructions-" in manual.page:
        return True
    return not _CATALOGS.search(manual.title) and bool(words(manual.title) & words(info.name))


def _look(settings: Settings, number: str) -> Link:
    """Premier passage : la page de LEGO, Internet Archive étant déjà lu en entier."""
    with manuals._client() as client:
        manual = manuals._from_lego(client, number)
    if manual is not None:
        return _found(settings, number, Link(manual.source, manual.page, manual.title))
    return _missing(settings, number, attempts=1)


def _found(settings: Settings, number: str, link: Link) -> Link:
    _put(settings, [(box_number(number), link)])
    return link


def _missing(settings: Settings, number: str, attempts: int) -> Link:
    delay = PATIENCE if attempts < 2 else LONG_PATIENCE
    link = Link(attempts=attempts, next_at=_iso(_now() + delay))
    _put(settings, [(box_number(number), link)])
    return link


# --- Passage sur tout le catalogue ----------------------------------------------------------


def _on_lego(info: SetInfo) -> bool:
    return info.year >= LEGO_SINCE and box_number(info.number).isdigit()


def queue(settings: Settings, sets: Sequence[SetInfo]) -> list[tuple[SetInfo, bool]]:
    """Sets à chercher maintenant : (set, pousser). Les jamais cherchés d'abord."""
    known, now = links(settings), _iso(_now())
    # Une notice déjà sur le Mac ne se cherche plus.
    here = {box_number(number) for number in downloaded(settings)}
    first: dict[str, tuple[SetInfo, bool]] = {}
    again: dict[str, tuple[SetInfo, bool]] = {}
    for info in sets:
        key = box_number(info.number)
        link = known.get(key)
        if key in here or key in first or key in again:
            continue
        if link is None and is_built(info):
            first[key] = (info, False)
        elif link is not None and not link.page and link.next_at <= now:
            again[key] = (info, True)
    return [*first.values(), *again.values()]


def downloaded(settings: Settings) -> set[str]:
    """Numéros complets des sets dont une notice a été trouvée et rangée sur le Mac."""
    root = settings.projects_dir / "_notices"
    return {path.parent.name for path in root.glob(f"*/{manuals.MANIFEST}")}


def sweep(
    settings: Settings,
    catalog: Catalog,
    *,
    limit: int | None = None,
    pause: float = PAUSE_S,
    say: Callable[[str], None] = lambda _: None,
) -> int:
    """Cherche ce qui doit l'être, et rend le nombre de sets regardés. Peut durer des heures."""
    sets = catalog.all_sets()
    if _is_old(_meta(settings, "archive_at")):
        try:
            say(f"Internet Archive : {read_archive(settings, sets)} sets reliés")
        except (httpx.HTTPError, ValueError, KeyError) as error:
            raise BrickFactoryError(f"liste d'Internet Archive illisible ({error})") from error
    todo = queue(settings, sets)
    # Sets que LEGO n'a pas : la liste d'Internet Archive suffit au premier passage.
    until = _iso(_now() + PATIENCE)
    offline = [info.number for info, deep in todo if not deep and not _on_lego(info)]
    _put(settings, ((box_number(n), Link(attempts=1, next_at=until)) for n in offline))
    todo = [(info, deep) for info, deep in todo if deep or _on_lego(info)][:limit]
    failures = done = 0
    for rank, (info, deep) in enumerate(todo):
        if is_paused(settings):
            say("Recherche en pause")
            break
        try:
            link = push(settings, info) if deep else _look(settings, info.number)
        except (httpx.HTTPError, ValueError, KeyError) as error:
            # Un site en panne ou qui refuse n'est pas une notice absente : rien n'est noté.
            failures += 1
            if failures >= _MAX_FAILURES:
                raise BrickFactoryError(f"site injoignable, reprise plus tard ({error})") from error
        else:
            failures = 0
            done += 1
            say(f"{rank + 1}/{len(todo)} {info.number} : {link.source or 'rien'}")
        if rank + 1 < len(todo):
            time.sleep(pause)
    return done


# --- Travail à part ---------------------------------------------------------------------------


def _job(settings: Settings) -> tuple[Path, Path]:
    return settings.data_dir / "notices.verrou", settings.data_dir / "notices.log"


def is_paused(settings: Settings) -> bool:
    return _meta(settings, "paused") == "1"


def set_paused(settings: Settings, paused: bool) -> None:
    _set_meta(settings, "paused", "1" if paused else "")


def is_running(settings: Settings) -> bool:
    return is_locked(_job(settings)[0])


def lastwords(settings: Settings) -> str:
    return last_line(_job(settings)[1])


def start(settings: Settings, sets: Sequence[SetInfo]) -> bool:
    """Lance le passage à part, s'il y a du travail et qu'il n'est ni en pause ni en cours."""
    if is_paused(settings) or is_running(settings):
        return False
    if not _is_old(_meta(settings, "archive_at")) and not queue(settings, sets):
        return False
    lock, log = _job(settings)
    return launch(["set", "links"], lock, log, settings)
