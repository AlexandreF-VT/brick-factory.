"""File d'impression : elle dit quoi faire ensuite, et ne contourne jamais la validation."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from brick_factory.api.app import create_app
from brick_factory.errors import ApprovalError, BrickFactoryError
from brick_factory.fabrication import build as fabrication
from brick_factory.fabrication.planning import FabricationPlan
from brick_factory.geometry.fabrication import FabricationParams
from brick_factory.project import queue as printing
from brick_factory.project.prints import PrintDesk, filament_stock, set_stock, stock_of
from brick_factory.project.queue import PrintQueue
from brick_factory.project.store import Store

from .test_prints import (
    CODE,
    VIEWER,
    _approve,
    _finish,
    desk,
    fast_code,
    plan,
    store,
)

__all__ = ["desk", "fast_code", "plan", "store"]


@pytest.fixture
def queue(store: Store, desk: PrintDesk) -> PrintQueue:
    return PrintQueue(store, desk)


def _states(queue: PrintQueue) -> list[tuple[int, str]]:
    return [(e["plate"], e["state"]) for e in queue.entries()]


def test_queue_never_prints_without_approval(
    queue: PrintQueue, plan: FabricationPlan, desk: PrintDesk
) -> None:
    assert queue.add("tour") == 2
    assert queue.add("tour") == 0  # déjà dans la file
    assert _states(queue) == [(1, "to_approve"), (2, "to_approve")]
    entry = queue.entries()[0]["id"]
    with pytest.raises(ApprovalError, match="aucune validation"):
        queue.send(entry, bed_is_clear=True)
    _approve(desk, plan, 1)
    assert _states(queue)[0] == (1, "ready")
    with pytest.raises(BrickFactoryError, match="vide"):
        queue.send(entry, bed_is_clear=False)
    queue.send(entry, bed_is_clear=True)
    assert _states(queue) == [(1, "printing"), (2, "to_approve")]


def test_finished_plate_leaves_the_queue(
    queue: PrintQueue, plan: FabricationPlan, desk: PrintDesk, monkeypatch: pytest.MonkeyPatch
) -> None:
    queue.add("tour")
    _approve(desk, plan, 1)
    queue.send(queue.entries()[0]["id"], bed_is_clear=True)
    _finish(monkeypatch)
    assert _states(queue) == [(2, "to_approve")]
    assert queue.add("tour") == 0  # le plateau 1 est imprimé, le 2 attend déjà
    assert queue.add("tour", plates=[1]) == 1  # demandé par son numéro : une copie de plus
    assert _states(queue) == [(2, "to_approve"), (1, "to_approve")]


def test_failed_plate_stays(queue: PrintQueue, plan: FabricationPlan, desk: PrintDesk) -> None:
    queue.add("tour")
    _approve(desk, plan, 1)
    queue.send(queue.entries()[0]["id"], bed_is_clear=True)
    desk.stop()
    first = queue.entries()[0]
    assert (first["state"], first["failed"]) == ("to_approve", True)


def test_order_and_colors(queue: PrintQueue, store: Store, plan: FabricationPlan) -> None:
    plan.plates[1].color_code = 1
    more = plan.plates[0].model_copy(update={"number": 3})
    plan.plates.append(more)
    fabrication.save(store, store.version("tour"), plan)
    queue.add("tour")
    queue.group_by_color()
    assert [e["plate"] for e in queue.entries()] == [1, 3, 2]
    ids = {e["plate"]: e["id"] for e in queue.entries()}
    queue.reorder([ids[2]])
    assert [e["plate"] for e in queue.entries()] == [2, 1, 3]
    with pytest.raises(BrickFactoryError, match="absents"):
        queue.reorder([999])
    queue.remove([ids[1]])
    assert [e["plate"] for e in queue.entries()] == [2, 3]


def test_remade_plate_is_not_sent(queue: PrintQueue, store: Store, plan: FabricationPlan) -> None:
    queue.add("tour", plates=[1])
    entry = queue.entries()[0]["id"]
    plan.plates[0].sha256 = "autre"
    fabrication.save(store, store.version("tour"), plan)
    assert _states(queue) == [(1, "changed")]
    with pytest.raises(BrickFactoryError, match="refait"):
        queue.send(entry, bed_is_clear=True)


def test_overview_tells_what_is_missing(
    queue: PrintQueue, store: Store, plan: FabricationPlan
) -> None:
    set_stock(store, "filament", "", 4, 15)
    queue.add("tour", plates=[1])
    state = printing.overview(store)
    red = state["filament"][0]
    assert (red["color"], red["stock"], red["queue"], red["all"]) == ("rouge", 15, 10, 20)
    assert (red["missing_queue"], red["missing"]) == (0, 5)
    tower = state["projects"][0]
    assert (tower["plates"], tower["done"], tower["seconds_left"]) == (2, 0, 7200)
    assert [p["number"] for p in tower["left"]] == [1, 2]
    printing.add_filament(store, "rouge", 1000)
    assert filament_stock(store)[4] == 1015


def test_overview_flags_plates_made_before_calibration(store: Store, plan: FabricationPlan) -> None:
    version = store.version("tour")
    assert not printing.overview(store)["projects"][0]["outdated"]
    plan.fabrication = FabricationParams(xy_shrink_percent=0.65)
    plan.options.calibration = "ancien"
    fabrication.save(store, version, plan)
    assert printing.overview(store)["projects"][0]["outdated"]


def test_coupons_do_not_enter_the_stock(
    store: Store, plan: FabricationPlan, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan.plates[0].items[0].part = "eprouvette:S1"
    real = PrintDesk(store)
    monkeypatch.setattr(type(real.printer), "name", "vraie")
    real.create_code(CODE)
    set_stock(store, "filament", "", 4, 100)
    _approve(real, plan)
    real.send(plan, 1, bed_is_clear=True)
    _finish(monkeypatch)
    real.sync()
    assert stock_of(store) == {}
    assert filament_stock(store) == {4: 90.0}


def test_api(store: Store, plan: FabricationPlan) -> None:
    client = TestClient(create_app(store.settings), base_url="http://127.0.0.1")
    url = "/api/workshop"

    def call(method: str, path: str, body: Any = None, headers: Any = VIEWER) -> Any:
        return client.request(method, f"{url}{path}", json=body, headers=headers)

    for method, path in (("POST", "/queue"), ("PUT", "/queue"), ("POST", "/filament")):
        assert (
            call(method, path, {"project": "tour", "color": 4, "grams": 1}, {}).status_code == 403
        )
    state = call("POST", "/queue", {"project": "tour"}).json()
    first, second = (e["id"] for e in state["queue"])
    state = call("PUT", "/queue", {"entries": [second, first]}).json()
    assert [e["id"] for e in state["queue"]] == [second, first]
    assert call("POST", f"/queue/{first}/send", {"bed_is_clear": True}, {}).status_code == 403
    refused = call("POST", f"/queue/{first}/send", {"bed_is_clear": True})
    assert refused.status_code == 409 and "validation" in refused.json()["detail"]
    assert len(call("DELETE", f"/queue/{first}").json()["queue"]) == 1
    state = call("POST", "/filament", {"color": 4, "grams": 1000, "add": True}).json()
    assert state["filament"][0]["stock"] == 1000
    assert any(c["name"] == "rouge" for c in call("GET", "/colors").json())
