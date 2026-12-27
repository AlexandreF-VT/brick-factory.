"""Coût, file par couleur, nuit, alertes, qualité : le suivi ne contourne jamais le verrou."""

from datetime import UTC, datetime, time, timedelta
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from brick_factory.api import watch
from brick_factory.api.app import create_app
from brick_factory.errors import ApprovalError, BrickFactoryError
from brick_factory.fabrication import build as fabrication
from brick_factory.fabrication.planning import FabricationPlan
from brick_factory.geometry.fabrication import resolve
from brick_factory.printer import PrinterState, PrinterStatus
from brick_factory.project import alerts, costs, night, preferences, quality
from brick_factory.project import queue as printing
from brick_factory.project.preferences import Preferences
from brick_factory.project.prints import PrintDesk
from brick_factory.project.quality import PrintRating
from brick_factory.project.queue import PrintQueue
from brick_factory.project.store import Store

from .test_prints import CODE, VIEWER, _approve, _finish, desk, fast_code, plan, store

__all__ = ["desk", "fast_code", "plan", "store"]


# --- Coût ----------------------------------------------------------------------------------


def test_cost_adds_filament_and_electricity(store: Store, plan: FabricationPlan) -> None:
    preferences.save(store, Preferences(kwh_price=0.20, watts=500, filament_price=20))
    cost = costs.for_plan(store, plan)  # 20 g et 2 h
    assert cost == {"filament": 0.4, "electricity": 0.2, "total": 0.6, "complete": True}
    plan.plates[1].sliced = None
    assert not costs.for_plan(store, plan)["complete"]


def test_filament_price_follows_the_advised_one(store: Store, plan: FabricationPlan) -> None:
    pricing = costs.Pricing(store)
    assert 5 < pricing.per_kg(4) < 60
    assert 5 < pricing.per_kg(999_999) < 60  # couleur absente du catalogue


# --- File ----------------------------------------------------------------------------------


def test_new_plates_join_their_color(store: Store, plan: FabricationPlan, desk: PrintDesk) -> None:
    plan.plates[1].color_code = 1
    plan.plates.append(plan.plates[0].model_copy(update={"number": 3}))
    fabrication.save(store, store.version("tour"), plan)
    queue = PrintQueue(store, desk)
    queue.add("tour", plates=[1, 2])
    queue.add("tour", plates=[3])
    assert [e["plate"] for e in queue.entries()] == [1, 3, 2]


def test_grouping_starts_with_the_loaded_spool(
    store: Store, plan: FabricationPlan, desk: PrintDesk, monkeypatch: pytest.MonkeyPatch
) -> None:
    _approve(desk, plan, 1)
    desk.send(plan, 1, bed_is_clear=True)
    _finish(monkeypatch)
    plan.plates[1].color_code = 1
    plan.plates.append(plan.plates[0].model_copy(update={"number": 3}))
    fabrication.save(store, store.version("tour"), plan)
    queue = PrintQueue(store, desk)
    queue.add("tour", plates=[2, 3])
    assert printing.overview(store)["spool_changes"] == {"now": 2, "best": 1}
    queue.group_by_color()
    assert [e["plate"] for e in queue.entries()] == [3, 2]
    assert printing.overview(store)["spool_changes"] == {"now": 1, "best": 1}


# --- Nuit ----------------------------------------------------------------------------------


def _line(number: int, hours: float, color: int = 4) -> dict[str, Any]:
    return {
        "id": number, "name": "Tour", "plate": number, "color": "rouge", "color_value": "#f00",
        "color_code": color, "seconds": round(hours * 3600), "state": "ready",
    }  # fmt: skip


def _hours(steps: list[dict[str, Any]]) -> list[tuple[int, str, bool]]:
    return [(s["entry"], s["start"][11:16], s["night"]) for s in steps]


PREFS = Preferences(bed_time=time(23, 0), wake_time=time(7, 0))


def test_long_plates_go_to_the_night() -> None:
    morning = datetime(2026, 12, 28, 9, 0).astimezone()
    steps = night.plan([_line(1, 7), _line(2, 5), _line(3, 6), _line(4, 7.5)], morning, PREFS, 4)
    # 7 h 30 dort ; 7 h puis 5 h tiennent dans la journée ; 6 h attend la nuit suivante ou le jour.
    assert _hours(steps)[:3] == [(1, "09:00", False), (2, "16:15", False), (4, "23:00", True)]
    assert steps[3]["entry"] == 3


def test_short_queue_does_not_wait_for_the_night() -> None:
    morning = datetime(2026, 12, 28, 9, 0).astimezone()
    assert _hours(night.plan([_line(1, 2)], morning, PREFS, None)) == [(1, "09:00", False)]


def test_plate_longer_than_the_night_starts_early() -> None:
    evening = datetime(2026, 12, 28, 20, 0).astimezone()
    assert _hours(night.plan([_line(1, 10)], evening, PREFS, None)) == [(1, "21:00", True)]
    assert _hours(night.plan([_line(1, 14)], evening, PREFS, None)) == [(1, "20:00", True)]


def test_nobody_empties_the_bed_at_night() -> None:
    late = datetime(2026, 12, 29, 2, 0).astimezone()
    assert _hours(night.plan([_line(1, 1)], late, PREFS, None)) == [(1, "07:00", False)]


@pytest.fixture
def evening(store: Store, plan: FabricationPlan, desk: PrintDesk) -> int:
    """Un plateau dans la file et un coucher dans deux heures. Renvoie son numéro de file."""
    now = datetime.now().astimezone()
    preferences.save(
        store,
        Preferences(
            bed_time=(now + timedelta(hours=2)).time().replace(microsecond=0),
            wake_time=(now + timedelta(hours=10)).time().replace(microsecond=0),
        ),
    )
    queue = PrintQueue(store, desk)
    queue.add("tour", plates=[1])
    return int(queue.entries()[0]["id"])


def _later(monkeypatch: pytest.MonkeyPatch, **delay: float) -> None:
    moment = datetime.now(UTC) + timedelta(**delay)
    monkeypatch.setattr(night, "_now", lambda: moment)


def test_night_start_needs_the_code_and_a_clear_bed(
    store: Store, plan: FabricationPlan, desk: PrintDesk, evening: int
) -> None:
    with pytest.raises(ApprovalError, match="code"):
        night.schedule(store, evening, bed_is_clear=True)
    _approve(desk, plan)
    with pytest.raises(BrickFactoryError, match="vide"):
        night.schedule(store, evening, bed_is_clear=False)
    assert night.scheduled(store) is None


def test_night_start_prints_once(
    store: Store, plan: FabricationPlan, desk: PrintDesk, evening: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    _approve(desk, plan)
    night.schedule(store, evening, bed_is_clear=True)
    assert night.run_due(store, desk) is None  # pas encore l'heure
    assert desk.sync().state is PrinterState.IDLE
    _later(monkeypatch, hours=2, minutes=1)
    assert night.run_due(store, desk) == {"started": True, "message": ""}
    assert desk.sync().state.busy
    assert night.run_due(store, desk) is None


@pytest.mark.parametrize("change", ["revoked", "approved_again", "removed", "asleep", "printed"])
def test_night_start_is_cancelled_when_in_doubt(
    store: Store, plan: FabricationPlan, desk: PrintDesk, evening: int, change: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    _approve(desk, plan)
    night.schedule(store, evening, bed_is_clear=True)
    before = len(desk.history())
    if change == "revoked":
        desk.revoke(plan, 1)
    elif change == "approved_again":
        _approve(desk, plan)
    elif change == "removed":
        PrintQueue(store, desk).remove([evening])
    elif change == "printed":
        _approve(desk, plan, 2)
        desk.send(plan, 2, bed_is_clear=True)
        _finish(monkeypatch)
        before += 1
    _later(monkeypatch, hours=2, minutes=45 if change == "asleep" else 1)
    result = night.run_due(store, desk)
    assert result is not None and not result["started"] and result["message"]
    assert len(desk.history()) == before
    assert night.last(store) is not None and night.scheduled(store) is None


# --- Alertes -------------------------------------------------------------------------------


class Phone:
    def __init__(self) -> None:
        self.received: list[dict[str, Any]] = []
        self.down = False

    def post(self, url: str, json: dict[str, Any], timeout: float) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("pas de réseau")
        self.received.append(json)
        return httpx.Response(200, request=httpx.Request("POST", url))


def test_nothing_is_sent_before_alerts_are_enabled(
    store: Store, plan: FabricationPlan, desk: PrintDesk
) -> None:
    phone = Phone()
    assert alerts.deliver(store, desk, desk.sync(), phone) == 0
    with pytest.raises(BrickFactoryError, match="activer"):
        alerts.push(store, "a", "b", client=phone)
    assert not phone.received


def test_end_and_failure_are_told_once(
    store: Store, plan: FabricationPlan, desk: PrintDesk, monkeypatch: pytest.MonkeyPatch
) -> None:
    phone = Phone()
    alerts.enable(store)
    _approve(desk, plan)
    desk.send(plan, 1, bed_is_clear=True)
    assert alerts.deliver(store, desk, desk.sync(), phone) == 0
    paused = PrinterStatus(PrinterState.PAUSED, "simulated")
    assert alerts.deliver(store, desk, paused, phone) == 1
    desk.stop()
    phone.down = True
    with pytest.raises(BrickFactoryError, match="réseau"):
        alerts.deliver(store, desk, desk.sync(), phone)
    assert alerts.describe(store)["error"]
    phone.down = False
    assert alerts.deliver(store, desk, desk.sync(), phone) == 1
    assert alerts.deliver(store, desk, desk.sync(), phone) == 0
    assert not alerts.describe(store)["error"]
    assert [m["title"] for m in phone.received] == ["Impression en pause", "Impression arrêtée"]
    assert phone.received[1]["message"].startswith("Plateau 1 sur 2, rouge (essai simulé).")
    assert "Tour" not in str(phone.received)  # le nom du projet reste sur le Mac


def test_watch_starts_the_night_plate_and_keeps_the_mac_awake(
    store: Store, plan: FabricationPlan, desk: PrintDesk, evening: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    class Awake(watch.StayAwake):
        wanted: bool | None = None

        def set(self, wanted: bool) -> None:
            self.wanted = wanted

    awake = Awake()
    watch.tick(store, awake)
    assert awake.wanted is False
    _approve(desk, plan)
    night.schedule(store, evening, bed_is_clear=True)
    watch.tick(store, awake)
    assert awake.wanted is True and not desk.history()
    _later(monkeypatch, hours=2, minutes=1)
    watch.tick(store, awake)
    assert len(desk.history()) == 1


# --- Qualité -------------------------------------------------------------------------------


@pytest.fixture
def real(store: Store, plan: FabricationPlan, monkeypatch: pytest.MonkeyPatch) -> PrintDesk:
    made = PrintDesk(store)
    monkeypatch.setattr(type(made.printer), "name", "vraie")
    monkeypatch.setattr(store.settings, "printer_adapter", "vraie")
    made.create_code(CODE)
    return made


def _printed(
    store: Store, desk: PrintDesk, plan: FabricationPlan, *, tuned: bool = True, stop: bool = False
) -> int:
    """Imprime le plateau 1 comme s'il venait d'être préparé avec les réglages du moment."""
    sliced = plan.plates[0].sliced
    assert sliced is not None
    if tuned:
        sliced.tuning = dict(quality.tuning(store).levels)
        plan.fit_base = quality.fit_base(resolve())
        plan.fit_level = quality.tuned_fit(store, resolve())[1]
    _approve(desk, plan)
    desk.send(plan, 1, bed_is_clear=True)
    if stop:
        desk.stop()
    else:
        with pytest.MonkeyPatch.context() as clock:
            _finish(clock)
            desk.sync()
            desk.printer.bed_cleared()
    return int(desk.history(1)[0]["id"])


def test_one_defect_twice_changes_one_setting(
    store: Store, real: PrintDesk, plan: FabricationPlan
) -> None:
    stringy = PrintRating(score=3, defects=["fils"])
    quality.rate(store, _printed(store, real, plan), stringy)
    assert quality.tuning(store).levels == {}
    second = _printed(store, real, plan)
    quality.rate(store, second, stringy)
    assert quality.tuning(store).filament() == {"nozzle_temperature": 265}
    # Des plateaux découpés avant la correction ne corrigent pas une deuxième fois.
    sliced = plan.plates[0].sliced
    assert sliced is not None
    sliced.tuning = {}
    for _ in range(3):
        quality.rate(store, _printed(store, real, plan, tuned=False), stringy)
    assert quality.tuning(store).levels == {"fils": 1}
    quality.rate(store, second, None)  # note effacée : les anciennes suffisent encore
    assert quality.tuning(store).levels == {"fils": 1}
    quality.reset(store)
    assert quality.tuning(store).levels == {}


def test_failed_print_counts_at_once_and_levels_are_capped(
    store: Store, real: PrintDesk, plan: FabricationPlan
) -> None:
    for _ in range(4):
        lifted = PrintRating(score=1, defects=["decolle"])
        quality.rate(store, _printed(store, real, plan, stop=True), lifted)
    found = quality.tuning(store)
    assert found.levels == {"decolle": 2}
    assert found.process()["brim_type"] == "outer_only"
    assert found.filament()["textured_plate_temp"] == 95
    assert quality.summary(store)["average"] == 1.0


def test_fit_is_corrected_step_by_step(
    store: Store, real: PrintDesk, plan: FabricationPlan
) -> None:
    quality.rate(store, _printed(store, real, plan), PrintRating(score=4, fit="trop_serre"))
    fab, level = quality.tuned_fit(store, resolve())
    assert level == -1 and fab.offsets.stud == fab.offsets.tube == -0.01
    assert fab.offsets.technic_hole == 0
    assert quality.summary(store)["changes"][0]["defect"] == "Emboîtement trop serré"
    quality.rate(store, _printed(store, real, plan), PrintRating(score=4, fit="un_peu_serre"))
    quality.rate(store, _printed(store, real, plan), PrintRating(score=5, fit="parfait"))
    quality.rate(store, _printed(store, real, plan), PrintRating(score=4, fit="un_peu_serre"))
    assert quality.tuned_fit(store, resolve())[1] == -1  # « parfait » remet le compte à zéro
    other = resolve().with_offsets(stud=0.05)
    assert quality.tuned_fit(store, other)[1] == 0  # nouvelle calibration : on repart de zéro


def test_simulated_or_running_prints_change_nothing(
    store: Store, plan: FabricationPlan, desk: PrintDesk, monkeypatch: pytest.MonkeyPatch
) -> None:
    _approve(desk, plan)
    desk.send(plan, 1, bed_is_clear=True)
    number = desk.history(1)[0]["id"]
    bad = PrintRating(score=1, defects=["fils"], fit="trop_serre")
    with pytest.raises(BrickFactoryError, match="en cours"):
        quality.rate(store, number, bad)
    desk.stop()
    quality.rate(store, number, bad)
    assert quality.tuning(store).levels == {} and quality.tuning(store).fits == {}
    assert printing.overview(store)["history"][0]["rating"]["score"] == 1
    with pytest.raises(BrickFactoryError, match="inconnue"):
        quality.rate(store, 999, bad)


# --- API -----------------------------------------------------------------------------------


def test_api(store: Store, plan: FabricationPlan) -> None:
    client = TestClient(create_app(store.settings), base_url="http://127.0.0.1")

    def call(method: str, path: str, body: Any = None, headers: Any = VIEWER) -> Any:
        return client.request(method, f"/api/workshop{path}", json=body, headers=headers)

    for method, path in (
        ("PUT", "/preferences"), ("POST", "/night"), ("DELETE", "/night"), ("POST", "/alerts"),
        ("POST", "/alerts/test"), ("DELETE", "/alerts"), ("PUT", "/prints/1/rating"),
        ("DELETE", "/prints/1/rating"), ("DELETE", "/quality"),
    ):  # fmt: skip
        assert call(method, path, {"entry": 1, "score": 3}, {}).status_code == 403
    wanted = {"kwh_price": 0.25, "watts": 400, "filament_price": 18, "bed_time": "23:15"}
    state = call("PUT", "/preferences", wanted).json()
    assert state["night"]["bed_time"] == "23:15" and state["projects"][0]["cost"]["total"] == 0.56
    entry = call("POST", "/queue", {"project": "tour"}).json()["queue"][0]["id"]
    refused = call("POST", "/night", {"entry": entry, "bed_is_clear": True})
    assert refused.status_code == 409 and "code" in refused.json()["detail"]
    topic = call("POST", "/alerts").json()["alerts"]["topic"]
    assert call("POST", "/alerts").json()["alerts"]["topic"] == topic and len(topic) > 25
    assert call("DELETE", "/alerts").json()["alerts"] == {"enabled": False}
