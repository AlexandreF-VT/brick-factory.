"""Notices existantes d'un set, quand aucun modèle 3D ne permet de calculer la nôtre.

Deux sources sont fouillées, dans l'ordre : le site de LEGO (surtout après 1996) et Internet
Archive (livrets numérisés, anciens sets compris). Au-delà, Claude cherche sur le web et donne
les adresses trouvées. Les fichiers restent hors Git, pour un usage personnel.
"""

from __future__ import annotations

import io
import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlsplit

import httpx
from pydantic import BaseModel, Field

from brick_factory.config import REPO_ROOT, Settings
from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.jobs import is_alive, places
from brick_factory.sources.rebrickable_catalog import box_number, set_number

LEGO_PAGE = "https://www.lego.com/en-us/service/building-instructions/{number}"
ARCHIVE = "https://archive.org"

MANIFEST = "notice.json"
_JOB = "travail.pid"
_LOG = "travail.log"
_MAX_BOOKLETS = 12
_MAX_BYTES = 600 << 20
#: Scan plus lourd : on prend la copie allégée faite par Internet Archive, s'il y en a une.
_HEAVY = 80 << 20
_LANGUAGE = re.compile(r"_[A-Z]{2,4}_BI_")
#: Collections d'Internet Archive consacrées aux notices LEGO.
_TRUSTED = ("lego-set-instructions", "legomanuals")


class Booklet(BaseModel):
    name: str
    url: str


class Manual(BaseModel):
    """Notice trouvée : un ou plusieurs livrets PDF."""

    set_number: str
    source: str
    page: str
    """Page où un humain peut vérifier la trouvaille."""
    title: str = ""
    booklets: list[Booklet]
    warnings: list[str] = Field(default_factory=list)


def folder(settings: Settings, number: str) -> Path:
    return settings.projects_dir / "_notices" / set_number(number)


def files(settings: Settings, manual: Manual) -> list[Path]:
    root = folder(settings, manual.set_number)
    return [root / booklet.name for booklet in manual.booklets]


def is_complete(settings: Settings, manual: Manual) -> bool:
    return all(path.is_file() for path in files(settings, manual))


def saved(settings: Settings, number: str) -> Manual | None:
    try:
        text = (folder(settings, number) / MANIFEST).read_text(encoding="utf-8")
        return Manual.model_validate_json(text)
    except (OSError, ValueError):
        return None


def find(settings: Settings, number: str) -> Manual:
    """Cherche la notice d'un set, sans la télécharger. Déjà trouvée : ne cherche plus."""
    number = set_number(number)
    known = saved(settings, number)
    if known is not None:
        return known
    problems = []
    with _client() as client:
        for source, search in (("site LEGO", _from_lego), ("Internet Archive", _from_archive)):
            try:
                manual = search(client, number)
            except (httpx.HTTPError, ValueError, KeyError) as error:
                problems.append(f"{source} injoignable ({error})")
                continue
            if manual is not None:
                manual.warnings += problems
                _save(settings, manual)
                return manual
    detail = f" ; {' ; '.join(problems)}" if problems else ""
    raise NotFoundError(f"pas de notice du set {number} chez LEGO ni sur Internet Archive{detail}")


def download(
    settings: Settings, manual: Manual, progress: Callable[[str], None] | None = None
) -> list[Path]:
    """Télécharge les livrets qui manquent."""
    paths = files(settings, manual)
    with _client() as client:
        for booklet, path in zip(manual.booklets, paths, strict=True):
            if path.is_file():
                continue
            if progress is not None:
                progress(booklet.name)
            partial = path.with_suffix(".part")
            try:
                with partial.open("wb") as out:
                    for chunk in _stream(client, booklet.url):
                        out.write(chunk)
                with partial.open("rb") as start:
                    if b"%PDF" not in start.read(1024):
                        raise BrickFactoryError(f"{booklet.url} n'est pas un PDF")
                partial.replace(path)
            finally:
                partial.unlink(missing_ok=True)
    return paths


def start(settings: Settings, number: str, urls: Sequence[str] = ()) -> None:
    """Lance ``bf set manual`` à part : un livret peut peser des centaines de Mo."""
    if is_running(settings, number):
        return
    root = folder(settings, number)
    root.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, "-m", "brick_factory", "set", "manual", number]
    for url in urls:
        command += ["--url", url]
    with (root / _LOG).open("wb") as log:
        process = subprocess.Popen(
            command,
            cwd=REPO_ROOT,
            env={**os.environ, **places(settings)},
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            start_new_session=True,
        )
    (root / _JOB).write_text(str(process.pid), encoding="ascii")


def is_running(settings: Settings, number: str) -> bool:
    try:
        return is_alive(int((folder(settings, number) / _JOB).read_text(encoding="ascii")))
    except (OSError, ValueError):
        return False


def wait(settings: Settings, number: str, seconds: float) -> bool:
    """Attend la fin du travail lancé par :func:`start` ; ``False`` s'il dure encore."""
    deadline = time.monotonic() + seconds
    while is_running(settings, number):
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.2)
    return True


def last_words(settings: Settings, number: str) -> str:
    """Dernière ligne du travail : la cause d'un échec."""
    try:
        text = (folder(settings, number) / _LOG).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return (text.strip().splitlines() or [""])[-1]


# --- Adresses trouvées par Claude --------------------------------------------------------


def from_urls(settings: Settings, number: str, urls: Sequence[str]) -> Manual | bytes:
    """Récupère ce que Claude a trouvé : livrets PDF, pages numérisées, ou modèle 3D.

    Les images sont réunies en un PDF, dans l'ordre donné. Un seul fichier qui n'est ni l'un
    ni l'autre est rendu tel quel : c'est peut-être un modèle LDraw ou Studio.
    """
    number = set_number(number)
    if not 1 <= len(urls) <= 300:
        raise BrickFactoryError("donner de 1 à 300 adresses")
    found: list[bytes] = []
    size = 0
    with _client() as client:
        for url in urls:
            data = b"".join(_stream(client, url))
            size += len(data)
            if size > _MAX_BYTES:
                raise BrickFactoryError("ces fichiers sont trop lourds (plus de 600 Mo)")
            found.append(data)
    pdf = [b"%PDF" in data[:1024] for data in found]
    if all(pdf):
        documents = found
    elif any(pdf):
        raise BrickFactoryError("donner soit des PDF, soit des images, pas les deux")
    else:
        pages = _as_pdf(found)
        if pages is None and len(found) == 1 and not _is_web_page(found[0]):
            return found[0]
        if pages is None:
            raise BrickFactoryError(
                "une de ces adresses est une page web, pas un fichier : "
                "donner les adresses directes des PDF ou des images"
            )
        documents = [pages]
    manual = Manual(
        set_number=number,
        source=urlsplit(urls[0]).hostname or "web",
        page=urls[0],
        booklets=[
            Booklet(name=_name(number, n, len(documents)), url=urls[min(n, len(urls) - 1)])
            for n in range(len(documents))
        ],
    )
    root = folder(settings, number)
    root.mkdir(parents=True, exist_ok=True)
    for path, data in zip(files(settings, manual), documents, strict=True):
        path.write_bytes(data)
    _save(settings, manual)
    return manual


def _is_web_page(data: bytes) -> bool:
    start = data[:2048].lstrip().lower()
    return start.startswith(b"<") or b"<html" in start


def _as_pdf(images: Sequence[bytes]) -> bytes | None:
    """Un PDF d'une page par image, ou ``None`` si l'une n'en est pas une."""
    from PIL import Image, UnidentifiedImageError

    pages = []
    for data in images:
        try:
            pages.append(Image.open(io.BytesIO(data)).convert("RGB"))
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
            return None
    out = io.BytesIO()
    pages[0].save(out, "PDF", save_all=True, append_images=pages[1:], resolution=150)
    return out.getvalue()


# --- Sources ----------------------------------------------------------------------------


def _from_lego(client: httpx.Client, number: str) -> Manual | None:
    short = box_number(number)
    page = LEGO_PAGE.format(number=short)
    with client.stream("GET", page) as response:
        if response.status_code == 404:
            return None
        response.raise_for_status()
        text = ""
        for chunk in response.iter_text():
            text += chunk
            if "</main>" in text[-len(chunk) - 7 :]:
                break  # le reste de la page (plus de la moitié) ne sert qu'à l'affichage
    found = re.findall(
        rf"https://assets\.prod\.dbix\.i\.lego\.com/pdf/{re.escape(short)}/[^\"\\\s<>]+?\.pdf"
        r"|https://www\.lego\.com/cdn/product-assets/[^\"\\\s<>]+?\.pdf",
        text,
    )
    if not found and "building-instructions" not in text and "Building Instructions" not in text:
        raise ValueError("page inattendue")  # ne pas conclure que la notice n'existe pas
    return _manual(number, "site officiel LEGO", page, "", list(dict.fromkeys(found)))


def _from_archive(client: httpx.Client, number: str) -> Manual | None:
    short = box_number(number)
    response = client.get(
        f"{ARCHIVE}/advancedsearch.php",
        params={
            "q": f"mediatype:texts AND (identifier:lego-building-instructions-{short}"
            f" OR title:(lego AND {short}))",
            "fl[]": ["identifier", "title", "collection"],
            "rows": 50,
            "output": "json",
        },
    )
    response.raise_for_status()
    # « LEGO 928 Galaxy Explorer », « 928 - … » : le numéro ouvre le titre. Ailleurs, ce serait
    # souvent un nombre de pièces ou un autre set.
    wanted = re.compile(rf"\W*(?:lego\W+)?(?:set\W+)?{short}\b(?!\W*(?:pi[eè]ces|pcs))", re.I)
    items = [
        item
        for item in response.json()["response"]["docs"]
        if wanted.match(_text(item.get("title", "")))
    ]
    items.sort(key=lambda item: not set(_TRUSTED) & set(_list(item.get("collection"))))
    for item in items:
        identifier = item["identifier"]
        details = client.get(f"{ARCHIVE}/metadata/{quote(identifier)}")
        details.raise_for_status()
        names = _archive_files(details.json().get("files", []))
        urls = [f"{ARCHIVE}/download/{quote(identifier)}/{quote(name)}" for name in names]
        page = f"{ARCHIVE}/details/{quote(identifier)}"
        manual = _manual(number, "Internet Archive", page, _text(item["title"]), urls)
        if manual is not None:
            return manual
    return None


def _archive_files(entries: Iterable[dict[str, Any]]) -> list[str]:
    """Livrets d'un article, sans les traductions ni les tirages presque identiques."""
    sizes = {
        entry["name"]: int(entry.get("size") or 0)
        for entry in entries
        if entry["name"].lower().endswith(".pdf") and entry.get("private") != "true"
    }
    originals = [name for name in sizes if not name.lower().endswith("_text.pdf")]
    originals = [name for name in originals if not _LANGUAGE.search(name)] or originals
    kept: list[str] = []
    for name in sorted(originals):
        if all(abs(sizes[name] - sizes[other]) > sizes[other] / 1000 for other in kept):
            kept.append(name)
    light = {name: f"{name[:-4]}_text.pdf" for name in kept}
    return [light[name] if sizes[name] > _HEAVY and light[name] in sizes else name for name in kept]


def _manual(number: str, source: str, page: str, title: str, urls: list[str]) -> Manual | None:
    if not urls:
        return None
    warnings = []
    if len(urls) > _MAX_BOOKLETS:
        warnings.append(f"{len(urls)} livrets trouvés, les {_MAX_BOOKLETS} premiers sont gardés")
    urls = urls[:_MAX_BOOKLETS]
    booklets = [Booklet(name=_name(number, n, len(urls)), url=url) for n, url in enumerate(urls)]
    return Manual(
        set_number=number,
        source=source,
        page=page,
        title=title,
        booklets=booklets,
        warnings=warnings,
    )


def _name(number: str, n: int, total: int) -> str:
    return f"{number}-notice.pdf" if total == 1 else f"{number}-notice-{n + 1}.pdf"


def _text(value: Any) -> str:
    return str(value[0] if isinstance(value, list) and value else value)


def _list(value: Any) -> list[str]:
    return value if isinstance(value, list) else [str(value)]


def _save(settings: Settings, manual: Manual) -> None:
    root = folder(settings, manual.set_number)
    root.mkdir(parents=True, exist_ok=True)
    data = json.dumps(manual.model_dump(), ensure_ascii=False, indent=1)
    (root / MANIFEST).write_text(data, encoding="utf-8")


# --- Réseau -----------------------------------------------------------------------------


def _client() -> httpx.Client:
    return httpx.Client(
        transport=_transport(),
        headers={"User-Agent": "brick-factory"},
        follow_redirects=True,
        timeout=60,
        event_hooks={"request": [_only_public]},
    )


def _only_public(request: httpx.Request) -> None:
    """Refuse une adresse du Mac ou du réseau de la maison, redirections comprises."""
    host = request.url.host
    if request.url.scheme not in ("http", "https"):
        raise BrickFactoryError(f"adresse refusée : {request.url}")
    try:
        found = {entry[4][0] for entry in socket.getaddrinfo(host, None)}
    except OSError:
        return  # nom inconnu : la connexion échouera d'elle-même
    if not all(ipaddress.ip_address(str(a).partition("%")[0]).is_global for a in found):
        raise BrickFactoryError(f"adresse refusée, elle n'est pas publique : {host}")


def _stream(client: httpx.Client, url: str) -> Iterable[bytes]:
    name = unquote(urlsplit(url).path.rsplit("/", 1)[-1]) or url
    try:
        with client.stream("GET", url) as response:
            if response.is_error:
                raise BrickFactoryError(f"{name} : le site a répondu {response.status_code}")
            size = 0
            for chunk in response.iter_bytes():
                size += len(chunk)
                if size > _MAX_BYTES:
                    raise BrickFactoryError(f"{name} est trop lourd (plus de 600 Mo)")
                yield chunk
    except (httpx.HTTPError, httpx.InvalidURL) as error:
        raise BrickFactoryError(f"{name} : téléchargement impossible ({error})") from error


def _transport() -> httpx.BaseTransport | None:
    """Transport réseau par défaut ; remplacé dans les tests."""
    return None
