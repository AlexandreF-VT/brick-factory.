"""Formes lisses : dessin, trous, contrôles, plateau, passage en briques."""

import asyncio
import base64
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import trimesh
from fastapi.testclient import TestClient
from mcp.server.mcpserver.exceptions import ToolError

from brick_factory import shapes
from brick_factory.api.app import create_app
from brick_factory.config import Settings, get_settings
from brick_factory.engine.generate import Options, generate_version
from brick_factory.engine.sketch import Volume, build
from brick_factory.errors import BrickFactoryError
from brick_factory.fabrication import build as fabrication
from brick_factory.fabrication.plate_file import read_plate
from brick_factory.guide import journey as journeys
from brick_factory.guide import trash
from brick_factory.mcp_server.server import mcp
from brick_factory.project.model import Brick, place
from brick_factory.project.prints import PrintDesk
from brick_factory.project.store import Store

from .slicer_fixture import install

CUBE = Volume(shape="box", size=(40, 40, 20), color="bleu")
HOLE = Volume(shape="cylinder", size=(10, 10, 22), at=(0, 0, -1), cut=True)


@pytest.fixture
def store(settings: Settings) -> Store:
    return Store(settings)


def test_cut_removes_matter_from_what_comes_before() -> None:
    (drilled,) = build([CUBE, HOLE], sides=96)
    assert drilled.is_watertight
    assert drilled.volume == pytest.approx(40 * 40 * 20 - np.pi * 25 * 20, rel=0.002)
    assert tuple(drilled.visual.face_colors[0]) == tuple(build([CUBE])[0].visual.face_colors[0])
    after = build([CUBE, HOLE, Volume(shape="box", size=(5, 5, 5))])
    assert after[1].volume == pytest.approx(125)
    for wrong in ([HOLE], [CUBE, CUBE.model_copy(update={"cut": True, "size": (50, 50, 30)})]):
        with pytest.raises(BrickFactoryError, match="cut"):
            build(wrong)


def test_tilt_turns_around_the_foot() -> None:
    (arm,) = build([Volume(shape="box", size=(2, 2, 10), at=(5, 0, 1), tilt=(0, 90))])
    assert arm.bounds[0] == pytest.approx([5, -1, 0])
    assert arm.bounds[1] == pytest.approx([15, 1, 2])
    (back,) = build([Volume(shape="box", size=(2, 2, 10), tilt=(-90, 0))])
    assert back.bounds[1][1] == pytest.approx(10)  # vers le fond


def test_shape_keeps_its_drawing_and_versions(store: Store) -> None:
    first = shapes.create(store, "Cale percée", volumes=[CUBE, HOLE], size_mm=80)
    assert (first.project_id, first.number, first.bricks) == ("forme-cale-percee", 1, 0)
    about = shapes.recipe(store, first)
    assert (about.size_mm, about.color, about.warnings) == ((80, 80, 40), "bleu", [])
    assert about.volumes == [CUBE, HOLE]
    (mesh,) = shapes.meshes(store, first)
    assert mesh.bounds.tolist() == [[-40, -40, 0], [40, 40, 40]]
    second = shapes.create(store, "forme-cale-percee", volumes=[CUBE], size_mm=40)
    assert (second.project_id, second.number) == (first.project_id, 2)
    assert shapes.describe(store, second)["name"] == "Cale percée"
    assert shapes.find(store, "Cale percée", 1) == first
    assert store.current_digest(first) == first.digest


def test_shape_refuses_what_it_cannot_draw(store: Store, tmp_path: Path) -> None:
    with pytest.raises(BrickFactoryError, match="soit"):
        shapes.create(store, "Vide")
    with pytest.raises(BrickFactoryError, match="taille"):
        shapes.create(store, "Vide", volumes=[CUBE], size_mm=2)
    with pytest.raises(BrickFactoryError):
        shapes.create(store, "Vide", volumes=[CUBE], color="invisible")
    model = place("Forme", [Brick(part="3001")])
    store.add_version(store.create_project("Forme brique").id, model, model.to_ldraw())
    with pytest.raises(BrickFactoryError, match="autre nom"):
        shapes.create(store, "brique", volumes=[CUBE])
    assert [p.id for p in store.projects()] == ["forme-brique"]


def test_faults_are_told(store: Store, tmp_path: Path) -> None:
    apart = Volume(shape="box", size=(5, 5, 5), at=(60, 0, 0))
    found = shapes.create(store, "Deux", volumes=[CUBE, apart])
    assert "2 morceaux" in shapes.recipe(store, found).warnings[0]
    stacked = Volume(shape="cylinder", size=(20.1, 20.1, 7.3), at=(0, 0, 20))
    found = shapes.create(store, "Posé", volumes=[CUBE, stacked], size_mm=77.7)
    assert shapes.recipe(store, found).warnings == []
    opened = build([CUBE])[0]
    opened.update_faces(np.arange(len(opened.faces)) > 1)
    opened.export(tmp_path / "ouvert.stl")
    found = shapes.create(store, "Ouvert", file=tmp_path / "ouvert.stl")
    assert "ouverte" in shapes.recipe(store, found).warnings[0]


def test_shape_prints_in_one_piece_without_entering_the_stock(
    store: Store, settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lid = Volume(shape="cylinder", size=(60, 60, 4), at=(0, 0, 19), color="rouge")
    version = shapes.create(store, "Table", volumes=[CUBE, lid], size_mm=60)
    options = shapes.print_options(120, "vert", 0.12)
    plan = fabrication.make(store, version, None, options)
    (plate,) = plan.plates
    assert (plate.color_name, plate.supports, len(plate.items)) == ("vert", True, 1)
    told = " ".join(plan.warnings)
    assert "supports" in told
    assert "seule couleur" in told
    kinds = read_plate(Path(plate.file))["kinds"]
    points = np.frombuffer(base64.b64decode(kinds[0]["vertices"]), "<f4").reshape(-1, 3)
    size = np.ptp(points, axis=0)
    assert size[0] == pytest.approx(120 / (1 - 0.0065), abs=0.01)  # retrait de l'ABS compensé
    assert size[2] == pytest.approx(46, abs=0.01)
    assert points[:, 2].min() == 0

    program = install(tmp_path / "studio")
    monkeypatch.setattr(store.settings, "bambu_studio", program)
    plan = fabrication.slice_all(store, version)
    assert plan.plates[0].error == ""
    assert '"sparse_infill_density": "15%"' in (tmp_path / "studio" / "seen.json").read_text()

    with pytest.raises(BrickFactoryError, match=r"trop grand.* cm au plus"):
        fabrication.make(store, version, None, shapes.print_options(400))
    thin = Volume(shape="box", size=(40, 1, 20))
    slim = shapes.create(store, "Mince", volumes=[thin], size_mm=40)
    assert "trop fin" in fabrication.make(store, slim, None).warnings[0]
    assert fabrication.status(store, slim)["plates"][0]["pieces"] == 1
    assert PrintDesk(store).printer.name == "simulated"


def test_largest_size_announced_really_fits(store: Store) -> None:
    version = shapes.create(store, "Cube", volumes=[CUBE], size_mm=40)
    with pytest.raises(BrickFactoryError) as refused:
        fabrication.make(store, version, None, shapes.print_options(500))
    largest = 10 * float(str(refused.value).split(" : ")[1].split(" cm")[0].replace(",", "."))
    assert largest > 200
    assert fabrication.make(store, version, None, shapes.print_options(largest)).plates


def test_shape_becomes_bricks_in_its_own_project(store: Store) -> None:
    version = shapes.create(store, "Cale", volumes=[CUBE, HOLE], size_mm=80)
    made, result = generate_version(store, "Cale", Options(size=10), shape=version)
    assert made.project_id == "cale"
    assert result.colors == ["bleu"]
    direct, _ = generate_version(store, "Direct", Options(size=10), volumes=[CUBE, HOLE])
    assert direct.bricks == made.bricks
    with pytest.raises(BrickFactoryError, match="sans briques"):
        generate_version(store, "forme-cale", Options(), shape=version)


# --- Claude et visionneuse ------------------------------------------------------------------


def _use(tool: str, **arguments: Any) -> Any:
    return asyncio.run(mcp.call_tool(tool, arguments))


def test_claude_draws_then_chooses(settings: Settings) -> None:
    get_settings.cache_clear()
    drawn = _use("shape_build", name="Cale", volumes=[CUBE.model_dump(), HOLE.model_dump()])
    text, picture = drawn.content
    assert '"forme-cale"' in text.text
    assert picture.type == "image"
    opened = _use("project_open", project="forme-cale").content[0].text
    assert '"cut":true' in opened
    for tool in ("model_check", "instructions_build"):
        with pytest.raises(ToolError, match=r"sans briques|LDraw"):
            _use(tool, project="forme-cale")
    with pytest.raises(ToolError, match="sans briques"):
        _use("model_build", project="forme-cale", bricks=[{"part": "3001"}])


def test_viewer_shows_the_shape(settings: Settings, store: Store) -> None:
    client = TestClient(create_app(settings), base_url="http://127.0.0.1:8765")
    shapes.create(store, "Cale", volumes=[CUBE, HOLE], size_mm=80)
    page = client.get("/api/projects/forme-cale/versions/1").json()
    assert page["bricks"] == []
    assert page["shape"]["size_mm"] == [80, 80, 40]
    (solid,) = client.get("/api/projects/forme-cale/versions/1/shape").json()["solids"]
    blue = trimesh.visual.color.to_rgba(build([CUBE])[0].visual.face_colors[0])
    assert solid["color"] == "#{:02x}{:02x}{:02x}".format(*blue[:3])
    picture = client.get("/api/projects/forme-cale/versions/1/picture.png")
    assert picture.headers["content-type"] == "image/png"
    (row,) = client.get("/api/library").json()
    assert (row["shape"], row["stage"], row["name"]) == (True, "model", "Cale")


def test_deleted_shape_takes_its_journey_and_frees_its_name(
    settings: Settings, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(journeys, "launch", lambda *_: True)
    made = journeys.create(settings, "idea", "Cale", text="une cale", goal="shape")
    first = shapes.create(store, "Cale", volumes=[CUBE], size_mm=80)
    client = TestClient(create_app(settings), base_url="http://127.0.0.1:8765")
    assert [j["id"] for j in client.get("/api/journeys").json()] == [made.id]
    trash.discard(store, first.project_id)
    assert client.get("/api/journeys").json() == []
    again = shapes.create(store, "Cale", volumes=[CUBE], size_mm=80)
    assert (again.project_id, again.number) == ("forme-cale-2", 1)
    assert (
        shapes.create(store, "Cale", volumes=[HOLE.model_copy(update={"cut": False})]).number == 2
    )
    trash.erase(store, first.project_id)
    with pytest.raises(BrickFactoryError):
        journeys.load(settings, made.id)
