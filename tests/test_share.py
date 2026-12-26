"""Notice sur l'iPhone ou l'iPad : un second serveur, qui ne montre qu'elle."""

import socket
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from brick_factory.api import share
from brick_factory.api.app import create_app
from brick_factory.api.share import NoticeShare, Shared
from brick_factory.config import Settings
from brick_factory.errors import BrickFactoryError
from brick_factory.project.model import Brick, place
from brick_factory.project.store import Store

pytest.importorskip("reportlab")


@pytest.fixture
def ready(settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    """Page compilée factice, et port libre sur cette machine."""
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "notice.html").write_text("<h1>Notice</h1>", encoding="utf-8")
    (dist / "index.html").write_text("app complète", encoding="utf-8")
    monkeypatch.setattr(share, "lan_address", lambda: "127.0.0.1")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    return settings.model_copy(update={"viewer_dist": dist, "share_port": port})


@pytest.fixture
def desk(ready: Settings) -> Iterator[NoticeShare]:
    found = NoticeShare(ready)
    yield found
    found.stop()


def _shared(tmp_path: Path, title: str = "Tour") -> Shared:
    pdf = tmp_path / "notice.pdf"
    pdf.write_bytes(b"%PDF")
    return Shared("tour", 1, lambda: {"title": title}, lambda: pdf)


def _get(url: str) -> httpx.Response:
    return httpx.get(url, trust_env=False, timeout=5, follow_redirects=True)


def test_the_link_shows_one_booklet_and_nothing_else(desk: NoticeShare, tmp_path: Path) -> None:
    status = desk.start(_shared(tmp_path))
    url = status["url"]
    assert "Notice" in _get(url).text
    assert _get(f"{url}notice.json").json() == {"title": "Tour"}
    assert _get(f"{url}notice.pdf").content == b"%PDF"
    root = url.rsplit("/", 2)[0]
    for path in ("/", "/faux/", "/faux/notice.json", "/api/health", "/api/projects", "/index.html"):
        assert _get(root + path).status_code == 404, path
    assert httpx.post(url, trust_env=False).status_code == 405
    assert status["qr"].startswith("<svg")


def test_a_new_link_closes_the_previous_one(desk: NoticeShare, tmp_path: Path) -> None:
    old = desk.start(_shared(tmp_path))["url"]
    new = desk.start(_shared(tmp_path, "Pont"))["url"]
    assert old != new
    assert _get(f"{old}notice.json").status_code == 404
    assert _get(f"{new}notice.json").json() == {"title": "Pont"}
    assert desk.stop() == {"active": False}
    with pytest.raises(httpx.ConnectError):
        _get(new)


def test_a_taken_port_is_explained(desk: NoticeShare, ready: Settings, tmp_path: Path) -> None:
    with socket.socket() as other:
        other.bind(("127.0.0.1", ready.share_port))
        other.listen()
        with pytest.raises(BrickFactoryError, match="BRICK_FACTORY_SHARE_PORT"):
            desk.start(_shared(tmp_path))
    assert desk.status() == {"active": False}


@pytest.mark.parametrize(
    ("address", "reason"), [("127.0.0.1", "aucun réseau"), ("8.8.8.8", "public")]
)
def test_only_a_home_network_is_used(
    address: str, reason: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Probe:
        def __init__(self, *_: object) -> None: ...
        def __enter__(self) -> "Probe":
            return self

        def __exit__(self, *_: object) -> None: ...
        def connect(self, _: object) -> None: ...
        def getsockname(self) -> tuple[str, int]:
            return address, 1

    monkeypatch.setattr(share.socket, "socket", Probe)
    with pytest.raises(BrickFactoryError, match=reason):
        share.lan_address()


def test_only_the_app_opens_a_link(ready: Settings) -> None:
    store = Store(ready)
    store.create_project("Tour")
    model = place("Tour", [Brick(part="3001")])
    store.add_version("tour", model, model.to_ldraw())
    client = TestClient(create_app(ready), base_url="http://127.0.0.1:8765")
    url = "/api/projects/tour/versions/1/share"
    assert client.post(url).status_code == 403
    refused = client.post(url, headers={"X-Brick-Factory": "viewer"})
    assert (refused.status_code, "notice" in refused.json()["detail"]) == (404, True)
    assert client.get("/api/share").json() == {"active": False}
