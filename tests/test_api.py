import asyncio
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from brick_factory import __version__
from brick_factory.api.app import create_app, view_events
from brick_factory.config import Settings
from brick_factory.project.model import Brick, place
from brick_factory.project.store import Store

VIEWER = {"X-Brick-Factory": "viewer"}


@pytest.fixture
def client(settings: Settings) -> TestClient:
    return TestClient(create_app(settings), base_url="http://127.0.0.1:8765")


@pytest.fixture
def version(settings: Settings) -> str:
    store = Store(settings)
    store.create_project("Tour")
    model = place("Tour", [Brick(part="3001"), Brick(part="3003", z=3, step=2)])
    store.add_version("tour", model, model.to_ldraw())
    return "/api/projects/tour/versions/1"


def test_health(client: TestClient) -> None:
    data = client.get("/api/health").json()
    assert (data["app"], data["status"], data["version"]) == ("brick-factory", "ok", __version__)
    assert data["viewers"] == 0


def test_nominal(client: TestClient) -> None:
    assert client.get("/api/nominal").json()["pitch"] == 8.0


def test_doctor(client: TestClient) -> None:
    assert client.get("/api/doctor").json()["total"] >= 10


def test_foreign_host_is_refused(client: TestClient) -> None:
    assert client.get("/api/health", headers={"Host": "exemple.com"}).status_code == 400


def test_red_brick(client: TestClient) -> None:
    pytest.importorskip("cadquery")
    data = client.get("/api/parts/brick_2x4", params={"color": "rouge"}).json()
    assert data["title"] == "Brique 2×4, rouge"
    assert data["bricks"][0]["color_code"] == 4
    assert "0 FILE 3001.dat" in data["ldraw"]
    assert client.get("/api/parts/licorne").status_code == 404


def test_version_and_approval(client: TestClient, version: str) -> None:
    data = client.get(version).json()
    assert data["steps"] == 2
    assert [row["count"] for row in data["bom"]] == [1, 1]
    assert data["approval"]["status"] == "none"

    url, body = f"{version}/approval", {"digest": data["digest"]}
    assert client.post(url, json=body).status_code == 403  # pas la visionneuse
    assert client.post(url, json={"digest": "x"}, headers=VIEWER).status_code == 409
    approved = client.post(url, json=body, headers=VIEWER).json()
    assert approved["status"] == "valid"
    assert "token" not in json.dumps(approved)
    assert client.delete(url, headers=VIEWER).json()["status"] == "revoked"


def test_events_send_each_view_and_count_tabs(settings: Settings) -> None:
    app, store = create_app(settings), Store(settings)

    async def scenario() -> None:
        stream = view_events(app, store)
        assert json.loads((await anext(stream))[6:])["kind"] == "empty"
        assert app.state.viewers == 1
        store.set_view("part", part="3001", color="4")
        assert json.loads((await anext(stream))[6:])["part"] == "3001"
        await stream.aclose()  # type: ignore[attr-defined]
        assert app.state.viewers == 0

    asyncio.run(scenario())


def test_viewer_is_served(settings: Settings, tmp_path: Path) -> None:
    settings.viewer_dist = tmp_path / "dist"
    settings.viewer_dist.mkdir()
    (settings.viewer_dist / "index.html").write_text("bonjour")
    client = TestClient(create_app(settings), base_url="http://localhost:8765")
    assert client.get("/").text == "bonjour"


def test_version_check(client: TestClient, version: str) -> None:
    pytest.importorskip("scipy")
    data = client.get(f"{version}/check").json()
    assert (data["status"], data["pieces"], data["studs"]) == ("ok", 2, 4)
