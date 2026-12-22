from pathlib import Path

import httpx
import pytest

from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.sources import omr

MODEL = b"0 FILE 9001 - Camion.ldr\r\n0 Camion\r\n"
FILES = {
    "/library/omr/9001-1.mpd": MODEL,
    "/library/omr/9001-1_Petite-Remorque.mpd": MODEL + b"0 Remorque\r\n",
    "/library/omr/9002-1.mpd": b"<!DOCTYPE html><title>Maintenance</title>",
}


@pytest.fixture
def requests(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    """Remplace le réseau par un petit site ; renvoie la liste des demandes reçues."""
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        data = FILES.get(request.url.path)
        return httpx.Response(200, content=data) if data else httpx.Response(404, text="<html>")

    monkeypatch.setattr(omr, "_transport", lambda: httpx.MockTransport(answer))
    return seen


def test_main_model_is_downloaded_once(requests: list[httpx.Request], tmp_path: Path) -> None:
    found = omr.fetch("9001-1", None, tmp_path / "omr")
    assert (found.name, found.data) == ("9001-1.mpd", MODEL)
    assert omr.fetch("9001-1", None, tmp_path / "omr") == found
    assert len(requests) == 1
    assert requests[0].headers["user-agent"] == "brick-factory"


@pytest.mark.parametrize("name", ["Petite Remorque", "9001-1_Petite-Remorque", " Petite-Remorque"])
def test_named_model(requests: list[httpx.Request], tmp_path: Path, name: str) -> None:
    assert omr.fetch("9001-1", name, tmp_path).name == "9001-1_Petite-Remorque.mpd"


def test_unknown_set_or_model(requests: list[httpx.Request], tmp_path: Path) -> None:
    with pytest.raises(NotFoundError, match=r"1234-1.*file"):
        omr.fetch("1234-1", None, tmp_path)
    with pytest.raises(NotFoundError, match="Grue"):
        omr.fetch("9001-1", "Grue", tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_a_web_page_is_not_a_model(requests: list[httpx.Request], tmp_path: Path) -> None:
    with pytest.raises(BrickFactoryError, match="pas un modèle LDraw"):
        omr.fetch("9002-1", None, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_network_down(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("hors ligne", request=request)

    monkeypatch.setattr(omr, "_transport", lambda: httpx.MockTransport(refuse))
    with pytest.raises(BrickFactoryError, match="injoignable"):
        omr.fetch("9001-1", None, tmp_path)


def test_model_name_cannot_leave_the_folder(requests: list[httpx.Request], tmp_path: Path) -> None:
    with pytest.raises(BrickFactoryError, match="nom de modèle"):
        omr.fetch("9001-1", "../../x", tmp_path)
    assert requests == []
