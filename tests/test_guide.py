"""Usage guidé : parcours, bibliothèque, vignettes et dépannage."""

import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from brick_factory import doctor, jobs, shapes
from brick_factory.api.app import create_app
from brick_factory.config import Settings
from brick_factory.engine.sketch import Volume
from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.fabrication import build as fabrication
from brick_factory.guide import help as troubleshooting
from brick_factory.guide import journey as journeys
from brick_factory.guide import library as shelves
from brick_factory.guide.journey import Journey
from brick_factory.instructions import build as notices
from brick_factory.project.model import Brick, place
from brick_factory.project.prints import PrintDesk
from brick_factory.project.store import Store
from brick_factory.sources import manuals, photo3d

VIEWER = {"X-Brick-Factory": "viewer"}


@pytest.fixture
def launched(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """Note les programmes lancés, sans les lancer."""
    seen: list[list[str]] = []
    monkeypatch.setattr(journeys, "launch", lambda args, *_: seen.append(list(args)) or True)
    monkeypatch.setattr(troubleshooting, "launch", lambda args, *_: seen.append(list(args)))
    monkeypatch.setattr(journeys.doctor, "ldraw_root", lambda _: None)
    return seen


@pytest.fixture
def client(settings: Settings, launched: list[list[str]]) -> TestClient:
    return TestClient(create_app(settings), base_url="http://127.0.0.1:8765")


def _tower(settings: Settings, name: str = "Tour") -> Store:
    store = Store(settings)
    project = store.create_project(name)
    model = place(name, [Brick(part="3001"), Brick(part="3003", z=3, step=2)])
    store.add_version(project.id, model, model.to_ldraw())
    return store


@pytest.fixture
def quick(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Notice et plateaux instantanés : seul l'enchaînement est essayé ici."""
    state: dict[str, Any] = {"plan": None, "sliced": SimpleNamespace(seconds=3600, grams=12.5)}

    def start(_store: Store, version: object, options: object = None) -> None:
        sliced = None if options is not None else state["sliced"]
        state["plan"] = SimpleNamespace(
            plates=[SimpleNamespace(number=1, color_code=4, sliced=sliced, error="profil absent")],
            skipped=[],
            from_stock=0,
        )

    ready = {"status": "ready", "steps": 2, "pages": 4}
    monkeypatch.setattr(notices, "check_ready", lambda *_: None)
    monkeypatch.setattr(notices, "status", lambda *_: ready)
    monkeypatch.setattr(fabrication, "start", start)
    monkeypatch.setattr(fabrication, "load", lambda *_: state["plan"])
    monkeypatch.setattr(fabrication, "require", lambda *_: state["plan"])
    monkeypatch.setattr(fabrication, "status", lambda *_: {"status": "ready"})
    monkeypatch.setattr(journeys, "find_tool", lambda *_: Path("/bambu-studio"))
    return state


# --- Parcours -----------------------------------------------------------------------------


def _lighthouse(settings: Settings, name: str = "Phare breton") -> None:
    base = Volume(shape="box", size=(32, 32, 20), color="blanc")
    top = Volume(shape="box", size=(16, 16, 21), at=(0, 0, 19), color="rouge")
    shapes.create(Store(settings), name, volumes=[base, top], size_mm=64)


def test_idea_is_drawn_smooth_then_built_in_bricks(
    settings: Settings, launched: list[list[str]], quick: dict[str, Any]
) -> None:
    made = journeys.create(settings, "idea", " Phare  breton ", text="Un phare rouge et blanc")
    assert (made.title, made.project, launched) == ("Phare breton", None, [])
    shown = journeys.describe(settings, made)
    assert (shown["ask"], shown["drawing"]) == ("claude", None)
    for told in ("questions", "« Phare breton »", "shape_build", "Un phare rouge et blanc"):
        assert told in shown["request"]
    with pytest.raises(BrickFactoryError, match="pas encore dessiné"):
        journeys.advance(settings, made.id, "next")

    _lighthouse(settings)
    shown = journeys.describe(settings, journeys.load(settings, made.id))
    assert (shown["ask"], shown["drawing"]["project"]) == ("object", "forme-phare-breton")
    with pytest.raises(BrickFactoryError, match="demander la correction"):
        journeys.advance(settings, made.id, "redo")
    with pytest.raises(BrickFactoryError, match="existe déjà"):
        journeys.create(settings, "idea", "Phare breton", text="Un autre")
    journeys.advance(settings, made.id, "next", size=8)
    assert launched == [["guide", "run", made.id]]

    found = journeys.run(settings, made.id)
    assert journeys.describe(settings, found)["ask"] == "model"
    assert found.project == "phare-breton"
    assert Store(settings).version("phare-breton").bricks > 0
    journeys.advance(settings, made.id, "next")
    done = journeys.run(settings, made.id)
    assert done.current is None
    assert done.steps[0].detail == "5,1 × 5,1 × 6,4 cm"
    assert [s.detail for s in done.steps][2:] == [
        "2 étapes sur 4 pages",
        "1 plateau, 1 couleur",
        "1 h 00 d'impression, 12 g d'ABS",
    ]
    assert journeys.describe(settings, done)["state"] == "done"
    with pytest.raises(BrickFactoryError, match="terminé"):
        journeys.advance(settings, made.id, "next")


def test_idea_can_stop_at_the_smooth_shape(
    settings: Settings,
    launched: list[list[str]],
    quick: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[Any] = []
    start = fabrication.start

    def note(store: Store, version: Any, options: Any = None) -> None:
        if options is not None:
            asked.append((version.project_id, options))
        start(store, version, options=options)

    monkeypatch.setattr(fabrication, "start", note)
    made = journeys.create(settings, "idea", "Phare breton", text="Un phare", goal="shape")
    assert [s.key for s in made.steps] == ["object", "plates", "slice"]
    assert "sans briques" in (journeys.describe(settings, made)["request"] or "")
    _lighthouse(settings)
    with pytest.raises(BrickFactoryError, match="couche"):
        journeys.advance(settings, made.id, "next", layer_height=0.3)
    journeys.advance(settings, made.id, "next", size_mm=120, color="Rouge")
    done = journeys.run(settings, made.id)
    assert done.current is None
    ((project, options),) = asked
    assert project == "forme-phare-breton"
    assert (options.size_mm, options.color, options.layer_height) == (120, "rouge", 0.2)
    assert [p.id for p in Store(settings).projects()] == ["forme-phare-breton"]

    journeys.forget(settings, made.id)  # l'identifiant est à la seconde près
    # Depuis l'app : la même forme, à une autre taille, puis en briques.
    again = journeys.create(settings, "project", "forme-phare-breton", size_mm=50)
    assert (again.goal, [s.key for s in again.steps]) == ("shape", ["plates", "slice"])
    journeys.run(settings, again.id)
    assert asked[-1][1].size_mm == 50
    journeys.forget(settings, again.id)
    bricks = journeys.create(settings, "shape", "forme-phare-breton", size=8)
    assert (bricks.title, bricks.steps[0].key) == ("Phare breton", "model")
    assert journeys.run(settings, bricks.id).project == "phare-breton"


def test_a_photo_or_a_set_cannot_skip_the_bricks(
    settings: Settings, launched: list[list[str]]
) -> None:
    for source, title in (("set", "889"), ("photo", "Tasse")):
        files = [("a.jpg", b"x")] if source == "photo" else []
        with pytest.raises(BrickFactoryError, match="sans briques"):
            journeys.create(settings, source, title, files=files, goal="shape")  # type: ignore[arg-type]
    _tower(settings)
    with pytest.raises(BrickFactoryError, match="en briques"):
        journeys.create(settings, "project", "tour", goal="shape")


def test_slicing_failure_can_be_retried(
    settings: Settings,
    launched: list[list[str]],
    quick: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _tower(settings)
    made = journeys.create(settings, "project", "tour")
    monkeypatch.setattr(journeys, "find_tool", lambda *_: None)
    step = journeys.run(settings, made.id).current
    assert step is not None
    assert (step.key, step.state) == ("slice", "failed")
    assert "Bambu Studio n'est pas installé" in step.detail

    monkeypatch.setattr(journeys, "find_tool", lambda *_: Path("/bambu-studio"))
    kept, quick["sliced"] = quick["sliced"], None
    journeys.advance(settings, made.id, "retry")
    step = journeys.run(settings, made.id).current
    assert step is not None
    assert step.detail == "Plateau 1 non découpé : profil absent"

    quick["sliced"] = kept
    journeys.advance(settings, made.id, "retry")
    assert journeys.run(settings, made.id).current is None


def test_photo_asks_about_the_object_then_the_model(
    settings: Settings, launched: list[list[str]], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    trimesh = pytest.importorskip("trimesh")
    pytest.importorskip("manifold3d")
    folder = tmp_path / "objet"
    folder.mkdir()
    trimesh.creation.box((0.5, 1.0, 0.4)).export(folder / photo3d.MODEL)
    asked: list[photo3d.Request] = []
    monkeypatch.setattr(photo3d, "is_running", lambda *_: False)
    monkeypatch.setattr(photo3d, "start", lambda _s, _n, request: asked.append(request))
    monkeypatch.setattr(photo3d, "status", lambda *_: {"status": "ready"})
    monkeypatch.setattr(photo3d, "load", lambda *_: (None, folder))

    made = journeys.create(settings, "photo", "Tasse", size=8, files=[("IMG 1.JPG", b"photo")])
    assert made.files == ["01-img-1.jpg"]
    found = journeys.run(settings, made.id)
    assert journeys.describe(settings, found)["ask"] == "object"
    assert asked[0].photos[0].read_bytes() == b"photo"

    journeys.advance(settings, made.id, "redo")
    journeys.run(settings, made.id)
    assert [request.seed for request in asked] == [0, 1]

    journeys.advance(settings, made.id, "next")
    found = journeys.run(settings, made.id)
    assert journeys.describe(settings, found)["ask"] == "model"
    assert (found.project, found.version) == ("tasse", 1)
    # Plus petit : une nouvelle version, pas un autre projet.
    journeys.advance(settings, made.id, "redo", size=5)
    found = journeys.run(settings, made.id)
    assert (found.project, found.version, found.size) == ("tasse", 2, 5)


def test_wrong_requests_are_explained(settings: Settings, launched: list[list[str]]) -> None:
    _tower(settings)
    for source, title, extra, message in (
        ("photo", "Tasse", {}, "ajouter une photo"),
        ("file", "Lampe", {"files": [("lampe.pdf", b"")]}, "format non lu"),
        ("file", "Lampe", {"files": [("a.stl", b""), ("b.stl", b"")]}, "1 fichier"),
        ("idea", "Phare", {}, "décrire l'objet"),
        ("idea", "?!", {"text": "un phare"}, "donner un nom"),
        ("idea", "tour", {"text": "une tour"}, "existe déjà"),
    ):
        with pytest.raises(BrickFactoryError, match=message):
            journeys.create(settings, source, title, **extra)  # type: ignore[arg-type]
    assert journeys.listing(settings) == []
    for bad in ("../tour", "inconnu"):
        with pytest.raises(NotFoundError):
            journeys.load(settings, bad)


def test_interrupted_journey_can_be_resumed(
    settings: Settings, launched: list[list[str]], quick: dict[str, Any]
) -> None:
    _tower(settings)
    made = journeys.create(settings, "project", "tour")
    # Rien ne tourne (Mac éteint) : l'étape prévue n'est pas présentée comme en cours.
    step = journeys.load(settings, made.id).current
    assert step is not None
    assert (step.state, "Interrompu" in step.detail) == ("failed", True)
    journeys.advance(settings, made.id, "retry")
    assert journeys.run(settings, made.id).current is None
    journeys.forget(settings, made.id)
    assert journeys.listing(settings) == []
    assert Store(settings).version("tour").number == 1


def test_set_without_model_uses_the_original_booklet(
    settings: Settings, launched: list[list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    work = journeys._Work(settings, Journey(id="x", source="set", title="1-1"))
    manual = SimpleNamespace(source="LEGO")
    monkeypatch.setattr(manuals, "find", lambda *_: manual)
    monkeypatch.setattr(manuals, "is_complete", lambda *_: True)
    told: list[str] = []
    assert work._original_notice("1-1", told.append) == ("done", "notice d'origine (LEGO)")

    def nowhere(*_: object) -> None:
        raise NotFoundError("rien")

    monkeypatch.setattr(manuals, "find", nowhere)
    assert work._original_notice("1-1", told.append)[0] == "skipped"


def test_natural_up_depends_on_the_format() -> None:
    from brick_factory.engine.form import natural_up

    assert natural_up(Path("scan.GLB")) == "y"
    assert natural_up(Path("piece.stl")) == "z"


def test_job_lock_lasts_as_long_as_the_program(settings: Settings, tmp_path: Path) -> None:
    lock, log = tmp_path / "travaux" / "verrou", tmp_path / "travaux" / "log"
    assert not jobs.is_locked(lock)
    assert jobs.launch(["--version"], lock, log, settings)
    assert jobs.is_locked(lock)
    assert not jobs.launch(["--version"], lock, log, settings)
    for _ in range(300):
        if not jobs.is_locked(lock):
            break
        time.sleep(0.1)
    assert not jobs.is_locked(lock)
    assert jobs.last_line(log)


# --- Bibliothèque ---------------------------------------------------------------------------


def _plan(sliced: int, count: int = 2) -> SimpleNamespace:
    plates = [SimpleNamespace(number=n + 1, sliced=n < sliced or None) for n in range(count)]
    return SimpleNamespace(plates=plates)


def test_shelf_tells_the_next_thing_to_do(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _tower(settings)
    store.create_project("Idée")
    store.create_project("Calibration M1")
    stages = {row["id"]: row["stage"] for row in shelves.shelf(store)}
    assert stages == {"tour": "model", "idee": "empty", "calibration-m1": "empty"}
    apart = {row["id"] for row in shelves.shelf(store) if row["calibration"]}
    assert apart == {"calibration-m1"}

    printed: set[int] = set()
    approved: set[int] = set()
    plan = _plan(sliced=1)
    monkeypatch.setattr(fabrication, "load", lambda *_: plan)
    monkeypatch.setattr(PrintDesk, "done", lambda _s, _p, n: int(n in printed))
    monkeypatch.setattr(
        PrintDesk,
        "approval_status",
        lambda _s, _p, plate: {"status": "valid" if plate.number in approved else "none"},
    )

    def stage() -> str:
        return next(r["stage"] for r in shelves.shelf(store) if r["id"] == "tour")

    assert stage() == "plates"
    plan = _plan(sliced=2)
    assert stage() == "to_approve"
    approved.add(1)
    assert stage() == "ready"
    printed.add(1)
    assert stage() == "printing"
    printed.add(2)
    assert stage() == "printed"
    shelves.set_built(store, "tour", True)
    assert stage() == "built"
    shelves.set_built(store, "tour", False)
    assert stage() == "printed"
    with pytest.raises(NotFoundError):
        shelves.set_built(store, "absent", True)


def test_a_broken_project_does_not_hide_the_others(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _tower(settings)

    def broken(*_: object) -> None:
        raise ValueError("plan illisible")

    monkeypatch.setattr(fabrication, "load", broken)
    (row,) = shelves.shelf(store)
    assert (row["stage"], row["problem"]) == ("model", "plan illisible")


# --- Dépannage --------------------------------------------------------------------------------


def _checks(settings: Settings, **changed: doctor.Status) -> list[doctor.Check]:
    found = []
    for check in doctor.run_checks(settings):
        status = changed.get(check.name.replace(" ", "_"), doctor.Status.OK)
        found.append(replace(check, status=status))
    return found


def test_topics_start_with_what_blocks(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    missing = doctor.Status.MISSING
    monkeypatch.setattr(troubleshooting, "_claude", lambda: None)
    rows = troubleshooting.topics(
        settings,
        _checks(settings, Bambu_Studio=missing, OrcaSlicer=missing, Visionneuse=missing),
    )
    blocked = [r.key for r in rows if r.state is troubleshooting.State.BLOCKED]
    assert [r.key for r in rows][: len(blocked)] == blocked == ["engine", "slicer"]
    engine = next(r for r in rows if r.key == "engine")
    assert engine.command.startswith("cd ")
    assert "npm run build" in engine.command

    rows = troubleshooting.topics(settings, _checks(settings, Bambu_Studio=missing))
    assert not [r for r in rows if r.state is troubleshooting.State.BLOCKED]
    assert next(r for r in rows if r.key == "backup").state is troubleshooting.State.OK
    _tower(settings)
    rows = troubleshooting.topics(settings, _checks(settings))
    assert next(r for r in rows if r.key == "backup").repair == "backup"


def test_only_known_repairs_start(client: TestClient, launched: list[list[str]]) -> None:
    assert client.post("/api/help/backup").status_code == 403
    assert client.post("/api/help/rm", headers=VIEWER).status_code == 404
    assert launched == []
    report = client.post("/api/help/backup", headers=VIEWER).json()
    assert launched == [["backup", "create"]]
    assert "Aide-moi à réparer Brick Factory" in report["claude"]


# --- Routes -------------------------------------------------------------------------------------


def test_journey_routes(client: TestClient, launched: list[list[str]]) -> None:
    form = {"source": "file", "title": "Lampe", "size": "16"}
    upload = {"files": ("../lampe.stl", b"solid")}
    assert client.post("/api/journeys", data=form, files=upload).status_code == 403
    made = client.post("/api/journeys", data=form, files=upload, headers=VIEWER).json()
    assert (made["title"], made["size"], len(made["steps"])) == ("Lampe", 16, 4)
    assert launched == [["guide", "run", made["id"]]]
    (listed,) = client.get("/api/journeys").json()
    assert listed["id"] == made["id"]
    url = f"/api/journeys/{made['id']}"
    refused = client.post(url, json={"action": "next"}, headers=VIEWER)
    assert refused.status_code >= 400
    too_big = client.post(url, json={"action": "retry", "size": 500}, headers=VIEWER)
    assert too_big.status_code == 422
    assert client.delete(url, headers=VIEWER).json() == {"removed": True}
    assert client.get(url).status_code == 404


def test_library_routes(client: TestClient, settings: Settings) -> None:
    _tower(settings)
    assert client.post("/api/projects/tour/built", json={"built": True}).status_code == 403
    client.post("/api/projects/tour/built", json={"built": True}, headers=VIEWER)
    (row,) = client.get("/api/library").json()
    assert (row["stage"], row["bricks"]) == ("built", 2)
    assert client.get("/api/manuals/1-1/1").status_code == 404


# --- Corbeille -------------------------------------------------------------------------------


def test_deleted_project_can_come_back(client: TestClient, settings: Settings) -> None:
    store = _tower(settings)
    store.approve(store.version("tour"), store.version("tour").digest)
    store.set_view("project", project="tour", version=1)
    assert client.delete("/api/projects/tour").status_code == 403
    assert client.delete("/api/projects/tour", headers=VIEWER).json()["name"] == "Tour"
    assert client.get("/api/library").json() == client.get("/api/projects").json() == []
    assert client.get("/api/projects/tour/versions/1").status_code == 404
    assert store.view()["kind"] == "empty"
    assert [p["name"] for p in client.get("/api/trash").json()] == ["Tour"]

    assert client.post("/api/trash/tour/restore", headers=VIEWER).json() == {"id": "tour"}
    assert client.get("/api/trash").json() == []
    assert client.get("/api/library").json()[0]["bricks"] == 2
    assert store.approval_status(store.version("tour")).status == "revoked"


def test_name_of_a_deleted_project_is_free_again(client: TestClient, settings: Settings) -> None:
    store = _tower(settings)
    client.delete("/api/projects/tour", headers=VIEWER)
    again = store.create_project("Tour")
    assert again.id == "tour-2"  # l'ancien identifiant garde son passé
    assert store.project("Tour") == again
    with pytest.raises(BrickFactoryError, match="existe déjà"):
        store.create_project("tour")
    with pytest.raises(BrickFactoryError, match="un autre projet"):
        store.restore("tour")


def test_erasing_removes_files_and_journeys_only_from_the_trash(
    client: TestClient, settings: Settings
) -> None:
    store = _tower(settings)
    _tower(settings, "Pont")
    made = journeys.create(settings, "idea", "Phare", text="un phare")
    store.create_project("Forme Phare")  # la forme dessinée par Claude pour ce parcours
    assert client.delete("/api/trash/tour", headers=VIEWER).status_code == 404
    for project in ("tour", "forme-phare"):
        client.delete(f"/api/projects/{project}", headers=VIEWER)
    assert client.get("/api/journeys").json() == []
    assert (settings.projects_dir / "tour").is_dir()
    assert client.delete("/api/trash", headers=VIEWER).json() == {"erased": 2}
    assert not (settings.projects_dir / "tour").exists()
    assert (settings.projects_dir / "pont").is_dir()
    with pytest.raises(NotFoundError):
        journeys.load(settings, made.id)
    assert store.names()["tour"] == "Tour"
    assert store.create_project("Tour").id == "tour-2"


def test_project_in_use_is_not_deleted(
    client: TestClient, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _tower(settings)
    monkeypatch.setattr(fabrication, "status", lambda *_: {"status": "running"})
    answer = client.delete("/api/projects/tour", headers=VIEWER)
    assert answer.status_code == 400 and "en préparation" in answer.json()["detail"]
    monkeypatch.undo()


def test_project_being_printed_is_not_deleted(
    client: TestClient, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _tower(settings)
    monkeypatch.setattr(PrintDesk, "is_printing", lambda *_: True)
    answer = client.delete("/api/projects/tour", headers=VIEWER)
    assert answer.status_code == 400 and "impression" in answer.json()["detail"]
