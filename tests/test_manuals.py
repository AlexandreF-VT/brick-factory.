"""Recherche de la notice d'origine d'un set, sur un petit site imaginaire."""

import io
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

pytest.importorskip("rebrickable")

from brick_factory.config import Settings
from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.sources import manuals

PDF = b"%PDF-1.4 essai"
LEGO = "https://assets.prod.dbix.i.lego.com/pdf"

Site = dict[str, bytes | int]


@pytest.fixture
def site(monkeypatch: pytest.MonkeyPatch) -> Site:
    """Chemin → contenu, ou code d'erreur. Le reste répond 404."""
    pages: Site = {
        "/advancedsearch.php": json.dumps({"response": {"docs": []}}).encode(),
    }

    def answer(request: httpx.Request) -> httpx.Response:
        found = pages.get(request.url.path, 404)
        if isinstance(found, int):
            return httpx.Response(found)
        return httpx.Response(200, content=found)

    monkeypatch.setattr(manuals, "_transport", lambda: httpx.MockTransport(answer))
    monkeypatch.setattr(manuals.socket, "getaddrinfo", _resolver("93.184.216.34"))
    return pages


def _resolver(address: str) -> Callable[..., list[Any]]:
    return lambda *_: [(0, 0, 0, "", (address, 0))]


def _archive(site: Site, items: dict[str, tuple[str, list[tuple[str, int]]]]) -> None:
    docs = [{"identifier": key, "title": title} for key, (title, _) in items.items()]
    site["/advancedsearch.php"] = json.dumps({"response": {"docs": docs}}).encode()
    for key, (_, entries) in items.items():
        files = [{"name": name, "size": str(size)} for name, size in entries]
        site[f"/metadata/{key}"] = json.dumps({"files": files}).encode()


def test_official_booklets_come_first(settings: Settings, site: Site) -> None:
    links = [f"{LEGO}/9001/1.pdf", f"{LEGO}/9001/2.pdf", f"{LEGO}/9001/1.pdf"]
    other = f"{LEGO}/77/9.pdf https://www.lego.com/cdn/cs/politique.pdf"
    site["/en-us/service/building-instructions/9001"] = f'"{links}" {other}'.encode()
    site["/pdf/9001/1.pdf"] = site["/pdf/9001/2.pdf"] = PDF
    manual = manuals.find(settings, "9001")
    assert manual.source == "site officiel LEGO"
    assert [b.url for b in manual.booklets] == links[:2]
    assert not manuals.is_complete(settings, manual)
    paths = manuals.download(settings, manual)
    assert [p.name for p in paths] == ["9001-1-notice-1.pdf", "9001-1-notice-2.pdf"]
    assert paths[0].read_bytes() == PDF
    # Ensuite, plus besoin du réseau.
    site.clear()
    assert manuals.find(settings, "9001-1") == manual
    assert manuals.download(settings, manual) == paths


def test_archive_keeps_the_right_set_and_one_print(settings: Settings, site: Site) -> None:
    site["/en-us/service/building-instructions/9001"] = 403
    _archive(
        site,
        {
            "autre": ("LEGO 77 with 9001 pieces", [("faux.pdf", 10)]),
            "pieces": ("LEGO 9001 pieces", [("faux.pdf", 10)]),
            "camion": (
                "LEGO 9001 Camion",
                [
                    ("a.pdf", 500_000_000),
                    ("a_text.pdf", 30_000_000),
                    ("b.pdf", 500_000_100),
                    ("9001_FR_BI_1.pdf", 7_000),
                    ("a_jp2.zip", 9_000),
                ],
            ),
        },
    )
    manual = manuals.find(settings, "9001")
    assert (manual.source, manual.title) == ("Internet Archive", "LEGO 9001 Camion")
    assert [b.url for b in manual.booklets] == ["https://archive.org/download/camion/a_text.pdf"]
    assert "injoignable" in manual.warnings[0]


def test_nothing_found(settings: Settings, site: Site) -> None:
    with pytest.raises(NotFoundError, match="Internet Archive"):
        manuals.find(settings, "9001")
    assert manuals.saved(settings, "9001") is None


def test_a_page_is_not_a_booklet(settings: Settings, site: Site) -> None:
    site["/en-us/service/building-instructions/9001"] = f'"{LEGO}/9001/1.pdf"'.encode()
    site["/pdf/9001/1.pdf"] = b"<html>Maintenance"
    manual = manuals.find(settings, "9001")
    with pytest.raises(BrickFactoryError, match="pas un PDF"):
        manuals.download(settings, manual)
    left = {p.name for p in manuals.folder(settings, "9001").iterdir()}
    assert left == {manuals.MANIFEST}


def test_addresses_found_by_claude(settings: Settings, site: Site) -> None:
    image = pytest.importorskip("PIL.Image")
    for n in (1, 2):
        out = io.BytesIO()
        image.new("RGB", (40, 30), "red").save(out, "PNG")
        site[f"/{n}.png"] = out.getvalue()
    site["/notice.pdf"] = PDF
    site["/page"] = b"<!DOCTYPE html><p>Notice"
    site["/modele.mpd"] = b"0 FILE camion.ldr\n"
    base = "https://exemple.org"

    pages = manuals.from_urls(settings, "9001", [f"{base}/1.png", f"{base}/2.png"])
    assert isinstance(pages, manuals.Manual)
    (path,) = manuals.files(settings, pages)
    assert path.read_bytes().count(b"/Type /Page\n") == 2 or b"/Count 2" in path.read_bytes()
    manual = manuals.from_urls(settings, "9001", [f"{base}/notice.pdf"])
    assert manuals.saved(settings, "9001") == manual
    assert path.read_bytes() == PDF
    assert manuals.from_urls(settings, "9001", [f"{base}/modele.mpd"]) == site["/modele.mpd"]
    with pytest.raises(BrickFactoryError, match="page web"):
        manuals.from_urls(settings, "9001", [f"{base}/page"])
    with pytest.raises(BrickFactoryError, match="404"):
        manuals.from_urls(settings, "9001", [f"{base}/absent.pdf"])


@pytest.mark.parametrize("address", ["127.0.0.1", "192.168.1.20", "::1"])
def test_home_network_is_refused(
    settings: Settings, site: Site, monkeypatch: pytest.MonkeyPatch, address: str
) -> None:
    site["/api/projects"] = PDF
    monkeypatch.setattr(manuals.socket, "getaddrinfo", _resolver(address))
    with pytest.raises(BrickFactoryError, match="publique"):
        manuals.from_urls(settings, "9001", ["http://piege.example/api/projects"])


def test_claude_is_told_to_keep_searching(
    settings: Settings, site: Site, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    from brick_factory.errors import NoModelError
    from brick_factory.mcp_server import server
    from brick_factory.sources import set_import

    def use(**arguments: Any) -> dict[str, Any]:
        result = asyncio.run(server.mcp.call_tool("set_instructions", arguments))
        data: dict[str, Any] = result.structured_content  # type: ignore[union-attr,assignment]
        return data

    def absent(number: str, *_: Any) -> None:
        raise NoModelError("pas dans l'OMR", number)

    monkeypatch.setattr(set_import, "set_version", absent)
    monkeypatch.setattr(server, "_library", lambda: object())
    answer = use(set_number="9001")
    assert answer["status"] == "not_found"
    assert "urls" in answer["next"]

    # Trouvée : le téléchargement se fait à part ; ici, sur place.
    def here(settings: Settings, number: str, urls: list[str] | None = None) -> None:
        if urls:
            manuals.from_urls(settings, number, urls)
        else:
            manuals.download(settings, manuals.find(settings, number))

    monkeypatch.setattr(manuals, "start", here)
    site["/n.pdf"] = PDF
    given = use(set_number="9001", urls=["https://exemple.org/n.pdf"])
    assert (given["status"], given["source"]) == ("found", "exemple.org")
    assert Path(given["files"][0]).read_bytes() == PDF
    assert use(set_number="9001")["files"] == given["files"]
