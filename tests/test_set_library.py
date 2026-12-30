"""Bibliothèque de tous les sets : photos, liens vers les notices, mise en attente."""

import asyncio
import io
import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

pytest.importorskip("rebrickable")

from brick_factory.api.app import create_app
from brick_factory.config import Settings
from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.guide import catalog as shelves
from brick_factory.sources import manuals, notice_links, set_photos
from brick_factory.sources.notice_links import State
from brick_factory.sources.rebrickable_catalog import Catalog, Item, box_number, set_number

from .catalog_fixture import build_catalog

VIEWER = {"X-Brick-Factory": "viewer"}
IMAGES = "https://cdn.rebrickable.com/media/sets"
LEGO_PAGE = "/en-us/service/building-instructions"
EMPTY = b"<main>Building Instructions</main>"
SETS = [
    ("9003-1", "Grue du port", 2010, 2, 80, f"{IMAGES}/9003-1/5.jpg"),
    ("9004-1", "Vieux moulin", 1975, 1, 40, "https://ailleurs.example/9004.jpg"),
    ("9005-1", "Porte-clés", 2015, 3, 0, ""),
]


@pytest.fixture(scope="module")
def catalog(tmp_path_factory: pytest.TempPathFactory) -> Catalog:
    extra = {"sets": SETS, "themes": [(3, "Gear", "")]}
    return build_catalog(tmp_path_factory.mktemp("catalogue"), extra)


@pytest.fixture
def site(monkeypatch: pytest.MonkeyPatch, catalog: Catalog) -> dict[str, Any]:
    """Chemin → contenu ou code d'erreur ; « seen » note les adresses demandées."""
    pages: dict[str, Any] = {"seen": [], "/advancedsearch.php": _items()}

    def answer(request: httpx.Request) -> httpx.Response:
        pages["seen"].append(str(request.url))
        found = pages.get(request.url.path, 404)
        if isinstance(found, int):
            return httpx.Response(found)
        kind = "image/x" if request.url.path.endswith((".jpg", ".png")) else "text/html"
        return httpx.Response(200, content=found, headers={"Content-Type": kind})

    monkeypatch.setattr(manuals, "_transport", lambda: httpx.MockTransport(answer))
    monkeypatch.setattr(
        manuals.socket, "getaddrinfo", lambda *_: [(0, 0, 0, "", ("93.184.216.34", 0))]
    )
    monkeypatch.setattr(shelves, "_catalog", lambda: catalog)
    return pages


def _items(*items: tuple[str, str, str]) -> bytes:
    docs = [{"identifier": i, "title": t, "collection": [c]} for i, t, c in items]
    return json.dumps({"response": {"docs": docs}}).encode()


def _states(settings: Settings) -> dict[str, State]:
    rows = shelves.browse(settings, shelves.Query(everything=True))["sets"]
    return {row["number"]: row["notice"]["state"] for row in rows}


def _later(monkeypatch: pytest.MonkeyPatch, delay: timedelta) -> None:
    now = notice_links._now()
    monkeypatch.setattr(notice_links, "_now", lambda: now + delay)


def test_browse_filters(settings: Settings, site: dict[str, Any]) -> None:
    def numbers(**query: Any) -> list[str]:
        rows = shelves.browse(settings, shelves.Query(**query))["sets"]
        return [row["number"] for row in rows]

    assert numbers() == ["9003-1", "9002-1", "9001-1", "9001-2", "9004-1"]
    assert "9005-1" in numbers(everything=True)
    assert numbers(text="camion GRAND") == ["9002-1"]
    assert numbers(text="9001")[0] == "9001-1"
    assert numbers(theme="Essais", decade=1970) == ["9004-1"]
    assert numbers(sort="parts")[0] == "9002-1"
    page = shelves.browse(settings, shelves.Query(), offset=1, limit=2)
    assert (page["total"], len(page["sets"])) == (5, 2)


def test_missing_notice_waits_then_is_pushed_then_goes_to_claude(
    settings: Settings, site: dict[str, Any], catalog: Catalog, monkeypatch: pytest.MonkeyPatch
) -> None:
    site["/advancedsearch.php"] = _items(
        ("lego-building-instructions-9001", "9001 - Camion", "lego-set-instructions"),
        ("annee", "LEGO 9003 nouveautés", "opensource"),  # aucun mot du nom : écarté
        ("cat", "LEGO 9004 catalogue moulin", "legocatalogs"),
    )
    pdf = "https://assets.prod.dbix.i.lego.com/pdf/9002/1.pdf"
    site[f"{LEGO_PAGE}/9002"] = f'<main>"{pdf}"</main>'.encode()
    site[f"{LEGO_PAGE}/9003"] = EMPTY
    assert notice_links.sweep(settings, catalog, pause=0) == 2
    assert _states(settings) == {
        "9001-1": State.FOUND,
        "9001-2": State.FOUND,
        "9002-1": State.FOUND,
        "9003-1": State.WAITING,
        "9004-1": State.WAITING,  # trop ancien pour LEGO : aucune page demandée
        "9005-1": State.NONE,
    }
    assert not any("9004" in url for url in site["seen"])

    # Pendant l'attente, rien n'est redemandé.
    site["seen"].clear()
    assert notice_links.sweep(settings, catalog, pause=0) == 0
    assert site["seen"] == []

    _later(monkeypatch, notice_links.PATIENCE + timedelta(minutes=1))
    # Trouvé par son numéro, mais le titre parle d'autre chose : refusé.
    site["/advancedsearch.php"] = _items(("x", "LEGO 9003 pages", "opensource"))
    site["/metadata/x"] = b'{"files": [{"name": "x.pdf", "size": "9"}]}'
    site["/library/omr/9004-1.mpd"] = b"0 FILE moulin.ldr"
    assert notice_links.sweep(settings, catalog, pause=0) == 2
    states = _states(settings)
    assert (states["9003-1"], states["9004-1"]) == (State.CLAUDE, State.FOUND)
    mill = shelves.entry(settings, shelves.one(settings, "9004"))
    assert mill["notice"]["model"]

    left = shelves.for_claude(settings, 10)
    assert [row["number"] for row in left["sets"]] == ["9003-1"]
    notice_links.record(settings, "9003-1", "https://exemple.org/grue")
    assert _states(settings)["9003-1"] == State.FOUND
    with pytest.raises(BrickFactoryError, match="invalide"):
        notice_links.record(settings, "9003-1", "javascript:alert(1)")


def test_employee_gifts_are_a_collection(
    settings: Settings, site: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gifts = [
        ("2011-1", "My Home", 1998, 1, 6, ""),
        ("2011-2", "LEGO Duck", 2011, 1, 91, ""),
        ("4002019-1", "Xmas-Wing", 2019, 2, 1039, ""),
    ]
    with_gifts = build_catalog(tmp_path / "cadeaux", {"sets": gifts})
    monkeypatch.setattr(shelves, "_catalog", lambda: with_gifts)
    (name,) = shelves.overview(settings)["collections"]
    for query in (shelves.Query(theme=name), shelves.Query("cadeau employés")):
        found = shelves.browse(settings, query)["sets"]
        assert [(s["number"], s["gift"]) for s in found] == [("4002019-1", True), ("2011-2", True)]
    # Notice connue d'avance, même quand la recherche automatique n'avait rien donné.
    notice_links._missing(settings, "4002019-1", attempts=2)
    assert _states(settings)["4002019-1"] == State.FOUND
    assert "4002019-1" not in {
        i.number for i, _ in notice_links.queue(settings, with_gifts.all_sets())
    }


def test_a_site_down_is_not_a_missing_notice(
    settings: Settings, site: dict[str, Any], catalog: Catalog
) -> None:
    site["/advancedsearch.php"] = _items(("autre", "LEGO 77 Autre", "legomanuals"))
    for number in (9001, 9002, 9003):
        site[f"{LEGO_PAGE}/{number}"] = 403
    with pytest.raises(BrickFactoryError, match="reprise plus tard"):
        notice_links.sweep(settings, catalog, pause=0)
    assert _states(settings)["9003-1"] == State.PENDING
    # Une page inattendue (contrôle anti-robot…) ne prouve rien non plus.
    site[f"{LEGO_PAGE}/9003"] = b"<html>Un instant</html>"
    with pytest.raises(BrickFactoryError, match="réessayer"):
        shelves.search_now(settings, "9003")


def test_reused_number_is_to_be_checked(
    settings: Settings, site: dict[str, Any], catalog: Catalog
) -> None:
    site["/advancedsearch.php"] = _items(("camion", "LEGO 9001 Camion", "legomanuals"))
    notice_links.read_archive(settings, catalog.all_sets())
    doubts = {
        n: shelves.entry(settings, shelves.one(settings, n))["notice"]["doubt"]
        for n in ("9001-1", "9001-2")
    }
    assert doubts == {"9001-1": False, "9001-2": True}


def test_pause(settings: Settings, site: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    launched: list[Any] = []
    monkeypatch.setattr(notice_links, "launch", lambda *args: launched.append(args) or True)
    client = TestClient(create_app(settings), base_url="http://127.0.0.1:8765")
    assert client.post("/api/catalog-search", json={"paused": True}).status_code == 403
    client.post("/api/catalog-search", json={"paused": True}, headers=VIEWER)
    assert not launched
    client.post("/api/catalog-search", json={"paused": False}, headers=VIEWER)
    assert launched[0][0] == ["set", "links"]


def test_routes_and_pictures(settings: Settings, site: dict[str, Any]) -> None:
    client = TestClient(create_app(settings), base_url="http://127.0.0.1:8765")
    overview = client.get("/api/catalog-overview").json()
    assert (overview["total"], overview["themes"]) == (6, ["Essais", "Gear"])
    assert client.get("/api/catalog", params={"q": "grue"}).json()["total"] == 1

    site["/media/sets/9003-1/5.jpg"] = b"grande"
    site["/media/thumbs/sets/9003-1/5.jpg/600x450p.jpg"] = b"petite"
    url = "/api/catalog/9003-1/picture"
    assert client.get(url).content == b"petite"
    assert client.get(url, params={"size": "large"}).content == b"grande"
    site.pop("/media/sets/9003-1/5.jpg")  # gardée sur le Mac
    assert client.get(url, params={"size": "large"}).content == b"grande"
    # Seules les photos de Rebrickable sont demandées.
    assert client.get("/api/catalog/9004-1/picture").status_code == 404
    assert not any("ailleurs.example" in seen for seen in site["seen"])
    assert client.get("/api/catalog/1234-1/picture").status_code == 404

    site[f"{LEGO_PAGE}/9003"] = EMPTY
    assert client.post("/api/catalog/9003-1/search").status_code == 403
    found = client.post("/api/catalog/9003-1/search", headers=VIEWER).json()
    assert found["notice"]["state"] == "claude"


def test_downloaded_notice_opens_from_the_mac(settings: Settings, site: dict[str, Any]) -> None:
    site["/n.pdf"] = b"%PDF-1.4"
    manuals.from_urls(settings, "9003", ["https://exemple.org/n.pdf"])
    row = shelves.entry(settings, shelves.one(settings, "9003"))
    assert row["notice"]["files"] == ["/api/manuals/9003-1/1"]
    assert _states(settings)["9003-1"] == State.FOUND


def test_claude_tool(settings: Settings, site: dict[str, Any], tmp_path: Path) -> None:
    from mcp.server.mcpserver.exceptions import ToolError

    from brick_factory.mcp_server.server import mcp

    def use(**arguments: Any) -> dict[str, Any]:
        result = asyncio.run(mcp.call_tool("set_library", arguments))
        data: dict[str, Any] = result.structured_content  # type: ignore[union-attr,assignment]
        return data

    assert use()["counts"] == {"pending": 5}
    saved = use(set_number="9003", page="https://exemple.org/grue")
    assert (saved["status"], saved["set"]) == ("saved", "9003-1")
    with pytest.raises(ToolError, match="aucun des trois"):
        use(page="https://exemple.org/grue")


def _image(color: str) -> bytes:
    out = io.BytesIO()
    pytest.importorskip("PIL.Image").new("RGBA", (40, 30), color).save(out, "PNG")
    return out.getvalue()


def test_missing_photo_comes_from_another_site(
    settings: Settings, site: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    site["/ItemImage/GN/0/9005.png"] = _image("red")
    site["/ItemImage/SN/0/9002-1.png"] = 503
    assert shelves.picture(settings, "9005", "large").read_bytes().startswith(b"\xff\xd8")
    with pytest.raises(NotFoundError):
        shelves.picture(settings, "9004", "small")
    # Absence retenue : les sites ne sont pas redemandés à chaque affichage.
    site["seen"].clear()
    with pytest.raises(NotFoundError):
        shelves.picture(settings, "9004", "small")
    assert site["seen"] == []
    # Un site en panne n'est pas une photo absente.
    with pytest.raises(BrickFactoryError, match="503"):
        shelves.picture(settings, "9002", "small")
    assert [s["number"] for s in shelves.without_photo(settings, 5)["sets"]] == ["9004-1"]

    site["/moulin.png"] = _image("blue")
    site["/piege.png"] = b"<svg onload='alert(1)'/>"
    for bad in ("piege.png", "absente.png"):
        with pytest.raises(BrickFactoryError):
            shelves.add_photo(settings, "9004", f"https://exemple.org/{bad}")
    shelves.add_photo(settings, "9004", "https://exemple.org/moulin.png")
    assert shelves.picture(settings, "9004", "small").is_file()
    assert shelves.without_photo(settings, 5)["left"] == 0
    with pytest.raises(BrickFactoryError, match="déjà"):
        shelves.add_photo(settings, "9003", "https://exemple.org/moulin.png")


def test_photo_of_the_contents(
    settings: Settings, site: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    brick, driver = f"{IMAGES}/brique.jpg", f"{IMAGES}/pilote.jpg"
    plain = "https://cdn.rebrickable.com/media/parts/elements/300121.jpg"
    extra: dict[str, list[tuple[Any, ...]]] = {
        "parts": [("3001pr0001", "Brick 2 x 4 Print", 1, "Plastic")],
        "elements": [("300121", "3001", 4, "")],
        "sets": [("9010-1", "Lot de deux", 2001, 2, 0, "")],
        "minifigs": [("fig-2", "Pilote", 1, driver)],
        "inventories": [
            (9, 1, "9010-1"),
            (10, 1, "9002-1"),
            (11, 2, "9002-1"),
            (12, 1, "9001-2"),
        ],
        "inventory_sets": [(9, "9002-1", 2)],
        "inventory_minifigs": [(11, "fig-2", 1)],
        "inventory_parts": [
            (10, "3024", 7, 50, "False", ""),
            (11, "3001", 4, 3, "False", brick),
            (11, "3001", 4, 1, "True", brick),
            (11, "3024", 7, 5, "False", ""),
            (12, "3001pr0001", 4, 1, "False", plain),
        ],
    }
    catalog = build_catalog(tmp_path / "autre", extra)
    monkeypatch.setattr(shelves, "_catalog", lambda: catalog)
    # Le lot n'a pas de photo, sa boîte non plus : on montre ce qu'elle contient, deux fois.
    items = catalog.contents("9010-1")
    assert items == [Item(2, driver), Item(6, brick), Item(10, "")]
    # La photo d'une brique unie n'est pas celle de la brique imprimée.
    assert catalog.contents("9001-2") == [Item(1, "")]
    assert catalog.contents("9003-1") == []

    site["/media/thumbs/sets/pilote.jpg/250x250p.jpg"] = _image("green")
    site["/media/thumbs/sets/brique.jpg/250x250p.jpg"] = _image("red")
    # La 1.5.0 avait noté ce set sans photo : il est cherché à nouveau.
    set_photos._put(settings, "9010-1", "")
    shelves.find_photos(settings, lambda _: None, pause=0)
    assert shelves.picture(settings, "9010", "large").read_bytes().startswith(b"\xff\xd8")
    assert set_photos.known(settings)["9010-1"][0] == "contenu"
    left = [s["number"] for s in shelves.without_photo(settings, 9)["sets"]]
    assert "9010-1" not in left and "9001-2" in left
    site["seen"].clear()
    assert shelves.find_photos(settings, lambda _: None, pause=0) == 0
    assert site["seen"] == []


def test_photo_sweep(settings: Settings, site: dict[str, Any]) -> None:
    site["/ItemImage/SN/0/9001-1.png"] = _image("green")
    said: list[str] = []
    assert shelves.find_photos(settings, said.append, pause=0) == 1
    assert said == ["Photos : 1 trouvées sur 5 cherchées"]
    site["seen"].clear()
    assert shelves.find_photos(settings, said.append, pause=0) == 0
    assert site["seen"] == []


def test_number_with_a_dash() -> None:
    assert (set_number("M20-2552-10"), box_number("M20-2552-10")) == ("M20-2552-10", "M20-2552")
    assert (set_number("889"), box_number("889-1")) == ("889-1", "889")
    for bad in ("../889", "889/1", "-1", ""):
        with pytest.raises(BrickFactoryError, match="invalide"):
            set_number(bad)
