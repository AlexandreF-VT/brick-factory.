"""Validation des impressions : rien ne part sans le code, et chaque refus est noté."""

import json
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from brick_factory.api.app import create_app
from brick_factory.cli import app
from brick_factory.config import Settings
from brick_factory.errors import ApprovalError, BrickFactoryError
from brick_factory.fabrication import build as fabrication
from brick_factory.fabrication.planning import FabricationPlan, Item, Options, Plate, Sliced
from brick_factory.printer import PrinterState, SimulatedPrinter, get_printer
from brick_factory.project import prints, signing
from brick_factory.project.hashing import file_sha256
from brick_factory.project.model import Brick, place
from brick_factory.project.prints import PrintDesk, filament_stock, set_stock, stock_of
from brick_factory.project.signing import ApprovalKey, WrongCodeError
from brick_factory.project.store import Store

CODE = "code-de-test"
VIEWER = {"X-Brick-Factory": "viewer"}


@pytest.fixture(autouse=True)
def fast_code(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(signing, "_COST", 2**10)


@pytest.fixture
def store(settings: Settings) -> Store:
    return Store(settings)


@pytest.fixture
def plan(store: Store) -> FabricationPlan:
    """Deux plateaux déjà découpés."""
    store.create_project("Tour")
    model = place("Tour", [Brick(part="3001"), Brick(part="3003", z=3)])
    version = store.add_version("tour", model, model.to_ldraw())
    folder = fabrication.folder(store, version)
    folder.mkdir(parents=True)
    plates = []
    for number, part in enumerate(("3001", "3003"), start=1):
        source, path = folder / f"p{number}.3mf", folder / f"p{number}.gcode.3mf"
        source.write_text("plateau")
        path.write_text(f"G-code {number}")
        plates.append(
            Plate(
                number=number, color_code=4, color_name="rouge", color_value="#C91A09",
                supports=False, first_step=1, volume_cm3=1.0,
                items=[Item(part=part, name=part, x=128, y=128)],
                file=str(source), sha256=file_sha256(source),
                sliced=Sliced(file=str(path), sha256=file_sha256(path), seconds=3600,
                              grams=10.0, slicer="Bambu Studio"),
            )
        )  # fmt: skip
    made = FabricationPlan(
        project="tour", version=1, digest=version.digest, options=Options(), plates=plates
    )
    fabrication._save(store, version, made)
    return made


@pytest.fixture
def desk(store: Store) -> PrintDesk:
    made = PrintDesk(store, SimulatedPrinter(store.settings, speed=1.0))
    made.create_code(CODE)
    return made


def _approve(desk: PrintDesk, plan: FabricationPlan, number: int = 1) -> dict[str, Any]:
    sliced = plan.plate(number).sliced
    assert sliced is not None
    return desk.approve(plan, number, sliced.sha256, CODE)


def _events(store: Store, name: str) -> list[dict[str, Any]]:
    with store._db() as db:
        rows = db.execute("SELECT * FROM events ORDER BY rowid").fetchall()
    return [dict(row) for row in rows if name in dict(row).values()]


def _finish(monkeypatch: pytest.MonkeyPatch, seconds: float = 1e6) -> None:
    """Avance l'horloge de l'imprimante simulée."""
    import time

    now = time.time()
    monkeypatch.setattr("brick_factory.printer.simulated.time.time", lambda: now + seconds)


# --- Code et signature ---------------------------------------------------------------------


def test_code_is_not_stored_and_cannot_be_replaced(settings: Settings) -> None:
    settings.ensure_dirs()
    key = ApprovalKey(settings.approval_key_file)
    assert key.created_at is None and not key.verify({}, "")
    with pytest.raises(ApprovalError, match="choisir d'abord"):
        key.sign(CODE, {})
    with pytest.raises(BrickFactoryError, match="au moins 6"):
        key.create("12345")
    key.create(CODE)
    assert CODE not in key.path.read_text()
    assert key.path.stat().st_mode & 0o077 == 0
    with pytest.raises(BrickFactoryError, match="existe déjà"):
        key.create("autre-code")
    signature = key.sign(CODE, {"a": 1})
    assert key.verify({"a": 1}, signature)
    assert not key.verify({"a": 2}, signature)
    assert not key.verify({"a": 1}, "pas une signature")
    with pytest.raises(WrongCodeError):
        key.sign("autre-code", {"a": 1})


def test_wrong_codes_lock(
    desk: PrintDesk, plan: FabricationPlan, monkeypatch: pytest.MonkeyPatch
) -> None:
    sliced = plan.plates[0].sliced
    assert sliced is not None
    for _ in range(prints.MAX_TRIES):
        with pytest.raises(WrongCodeError):
            desk.approve(plan, 1, sliced.sha256, "mauvais-code")
    with pytest.raises(ApprovalError, match="attendre 5 minutes"):
        _approve(desk, plan)
    later = prints._now() + timedelta(minutes=6)
    monkeypatch.setattr(prints, "_now", lambda: later)
    assert _approve(desk, plan)["status"] == "valid"


# --- Refus ---------------------------------------------------------------------------------


def _nothing(desk: PrintDesk, plan: FabricationPlan) -> None:
    pass


def _modified(desk: PrintDesk, plan: FabricationPlan) -> None:
    _approve(desk, plan)
    assert plan.plates[0].sliced is not None
    Path(plan.plates[0].sliced.file).write_text("autre G-code")


def _revoked(desk: PrintDesk, plan: FabricationPlan) -> None:
    _approve(desk, plan)
    desk.revoke(plan, 1)


def _other_plate(desk: PrintDesk, plan: FabricationPlan) -> None:
    _approve(desk, plan, 2)


def _tamper(change: dict[str, Any]) -> Callable[[PrintDesk, FabricationPlan], None]:
    """Un programme écrit dans la base une validation arrangée à sa façon."""

    def act(desk: PrintDesk, plan: FabricationPlan) -> None:
        _approve(desk, plan)
        with desk.store._db() as db:
            row = db.execute("SELECT content FROM print_approvals").fetchone()
            content = json.dumps({**json.loads(row["content"]), **change})
            db.execute("UPDATE print_approvals SET content = ?", (content,))

    return act


def _new_key(desk: PrintDesk, plan: FabricationPlan) -> None:
    """Clé remplacée : ce que l'ancien code a signé ne vaut plus rien."""
    _approve(desk, plan)
    desk.key.path.unlink()
    desk.key.create("code-du-pirate")


@pytest.mark.parametrize(
    ("prepare", "reason"),
    [
        (_nothing, "aucune validation"),
        (_modified, "a changé"),
        (_revoked, "retirée"),
        (_other_plate, "aucune validation"),
        (_tamper({"signature": "AAAA"}), "pas signée"),
        (_tamper({"expires_at": "2099-01-01T00:00:00+00:00"}), "pas signée"),
        (_tamper({"printer": "bambu_lan"}), "pas signée"),
        (_new_key, "pas signée"),
    ],
)
def test_send_is_refused_and_logged(
    desk: PrintDesk,
    plan: FabricationPlan,
    prepare: Callable[[PrintDesk, FabricationPlan], None],
    reason: str,
) -> None:
    prepare(desk, plan)
    with pytest.raises(ApprovalError, match=reason):
        desk.send(plan, 1, bed_is_clear=True)
    assert desk.printer.status().state is PrinterState.IDLE
    assert desk.history() == []
    assert len(_events(desk.store, "print_refused")) == 1


def test_expired_approval(
    desk: PrintDesk, plan: FabricationPlan, monkeypatch: pytest.MonkeyPatch
) -> None:
    _approve(desk, plan)
    later = prints._now() + timedelta(hours=25)
    monkeypatch.setattr(prints, "_now", lambda: later)
    with pytest.raises(ApprovalError, match="expiré"):
        desk.send(plan, 1, bed_is_clear=True)


def test_approval_is_for_the_displayed_file(desk: PrintDesk, plan: FabricationPlan) -> None:
    with pytest.raises(ApprovalError, match="recharger"):
        desk.approve(plan, 1, "0" * 64, CODE)
    plan.plates[0].sliced = None
    with pytest.raises(ApprovalError, match="découpé"):
        desk.approve(plan, 1, "0" * 64, CODE)


# --- Impression simulée --------------------------------------------------------------------


def test_full_print_cycle(
    desk: PrintDesk, plan: FabricationPlan, monkeypatch: pytest.MonkeyPatch
) -> None:
    _approve(desk, plan)
    with pytest.raises(BrickFactoryError, match="bed_is_clear"):
        desk.send(plan, 1, bed_is_clear=False)
    assert desk.send(plan, 1, bed_is_clear=True)["seconds"] == 3600
    assert desk.printer.status().state is PrinterState.PREPARING
    # Une validation ne sert qu'une fois, et une impression bloque la suivante.
    with pytest.raises(ApprovalError, match="déjà servi"):
        desk.send(plan, 1, bed_is_clear=True)
    _approve(desk, plan, 2)
    with pytest.raises(BrickFactoryError, match="déjà en cours"):
        desk.send(plan, 2, bed_is_clear=True)
    _finish(monkeypatch, 600 + 1800)
    status = desk.sync()
    assert status.state is PrinterState.PRINTING
    assert status.progress == pytest.approx(0.5, abs=0.01)
    _finish(monkeypatch)
    assert desk.sync().state is PrinterState.FINISHED
    assert (desk.done(plan, 1), desk.done(plan, 2)) == (1, 0)
    assert stock_of(desk.store) == {}  # rien n'est réellement fabriqué
    desk.send(plan, 2, bed_is_clear=True)
    assert [p["result"] for p in desk.history()] == ["running", "done"]
    # Un plan refait avec d'autres pièces n'hérite pas des anciennes impressions.
    plan.plates[0].items *= 2
    assert desk.done(plan, 1) == 0


def test_stop_and_failure(
    desk: PrintDesk, plan: FabricationPlan, monkeypatch: pytest.MonkeyPatch
) -> None:
    _approve(desk, plan)
    desk.send(plan, 1, bed_is_clear=True)
    desk.stop()
    assert desk.printer.status().state is PrinterState.ERROR
    assert (desk.done(plan, 1), desk.history()[0]["result"]) == (0, "failed")
    with pytest.raises(BrickFactoryError, match="aucune impression"):
        desk.stop()
    desk.printer = SimulatedPrinter(desk.store.settings, speed=1.0, fail_at=0.3)
    _approve(desk, plan)
    desk.send(plan, 1, bed_is_clear=True)
    _finish(monkeypatch)
    status = desk.sync()
    assert (status.state, status.progress) == (PrinterState.ERROR, 0.3)


def test_real_print_updates_stock(
    desk: PrintDesk, plan: FabricationPlan, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(desk.printer, "name", "essai")
    set_stock(desk.store, "filament", "", 4, 1000)
    _approve(desk, plan)
    desk.send(plan, 1, bed_is_clear=True)
    _finish(monkeypatch)
    desk.sync()
    desk.sync()
    assert stock_of(desk.store) == {("3001", 4): 1}
    assert filament_stock(desk.store) == {4: 990.0}


def test_lan_printer_is_not_written_yet(
    settings: Settings, store: Store, plan: FabricationPlan
) -> None:
    printer = get_printer(settings.model_copy(update={"printer_adapter": "bambu_lan"}))
    desk = PrintDesk(store, printer)
    desk.create_code(CODE)
    _approve(desk, plan)
    with pytest.raises(BrickFactoryError, match="injoignable"):
        desk.send(plan, 1, bed_is_clear=True)
    with pytest.raises(BrickFactoryError, match="H1"):
        printer.start("p1.gcode.3mf", None, 1)
    with pytest.raises(BrickFactoryError, match="inconnue"):
        get_printer(settings.model_copy(update={"printer_adapter": "autre"}))


def test_printer_checks_again_by_itself(desk: PrintDesk, plan: FabricationPlan) -> None:
    """L'imprimante contrôle ce qu'elle a reçu, même appelée sans passer par PrintDesk."""
    _approve(desk, plan)
    found = desk._latest(plan, 1)
    assert found is not None and plan.plates[0].sliced is not None
    approval, printer = found[0], desk.printer
    remote = printer.upload(Path(plan.plates[0].sliced.file))
    for bad in (None, replace(approval, signature=""), replace(approval, plate=2)):
        with pytest.raises(ApprovalError):
            printer.start(remote, bad, 3600)
    (desk.store.settings.data_dir / "simulated_printer/uploads" / remote).write_text("pirate")
    with pytest.raises(ApprovalError, match="a changé"):
        printer.start(remote, approval, 3600)
    assert printer.status().state is PrinterState.IDLE


# --- API et ligne de commande --------------------------------------------------------------


def test_api_approval(settings: Settings, store: Store, plan: FabricationPlan) -> None:
    client = TestClient(create_app(settings), base_url="http://127.0.0.1:8765")
    url = "/api/projects/tour/versions/1/plates"
    listing = client.get(url).json()
    assert listing["code_created_at"] is None
    assert [p["approval"]["status"] for p in listing["plates"]] == ["none", "none"]
    body = {"sha256": listing["plates"][0]["sha256"], "code": CODE}
    # Sans la visionneuse, puis sans code choisi, puis avec un mauvais code : refusé.
    assert client.post(f"{url}/1/approval", json=body).status_code == 403
    assert client.post("/api/approval-code", json={"code": CODE}).status_code == 403
    assert client.post(f"{url}/1/approval", json=body, headers=VIEWER).status_code == 409
    made = client.post("/api/approval-code", json={"code": CODE}, headers=VIEWER)
    assert made.json()["code_created_at"]
    wrong = client.post(f"{url}/1/approval", json={**body, "code": "mauvais"}, headers=VIEWER)
    assert wrong.status_code == 409 and "mauvais" not in wrong.text
    right = client.post(f"{url}/1/approval", json=body, headers=VIEWER)
    assert right.json()["status"] == "valid"
    assert client.get("/api/printer").json()["state"] == "idle"
    revoked = client.delete(f"{url}/1/approval", headers=VIEWER)
    assert revoked.json()["status"] == "revoked"


def test_cli_refuses_without_approval(plan: FabricationPlan, store: Store) -> None:
    result = CliRunner().invoke(app, ["printer", "send", "tour", "1", "--bed-is-clear"])
    assert result.exit_code == 1 and "aucune validation" in result.output
    assert "idle" in CliRunner().invoke(app, ["printer", "status"]).output
