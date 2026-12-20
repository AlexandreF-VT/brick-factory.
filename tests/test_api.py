from fastapi.testclient import TestClient

from brick_factory import __version__
from brick_factory.api.app import create_app
from brick_factory.config import Settings


def test_health(settings: Settings) -> None:
    client = TestClient(create_app(settings))
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__}


def test_nominal(settings: Settings) -> None:
    client = TestClient(create_app(settings))
    assert client.get("/api/nominal").json()["pitch"] == 8.0


def test_doctor(settings: Settings) -> None:
    client = TestClient(create_app(settings))
    report = client.get("/api/doctor").json()
    assert report["total"] >= 10
