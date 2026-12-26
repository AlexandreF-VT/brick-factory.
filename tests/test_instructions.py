"""Notice de montage : ordre, découpage, dessin, PDF, fichier LDraw et outils."""

import asyncio
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from brick_factory.api.app import create_app
from brick_factory.config import Settings, get_settings
from brick_factory.errors import BrickFactoryError
from brick_factory.instructions import build as notices
from brick_factory.instructions.plan import (
    HOME,
    Adjustment,
    Plan,
    Scene,
    adjust,
    make_plan,
    replay,
)
from brick_factory.instructions.structure import read_structure
from brick_factory.project.model import Brick, place
from brick_factory.project.store import Store, Version
from brick_factory.sources.ldraw_geometry import LDrawLibrary
from brick_factory.sources.ldraw_model import read_model

for name in ("ldraw", "scipy", "reportlab", "PIL"):
    pytest.importorskip(name)

IDENTITY = "1 0 0 0 1 0 0 0 1"
#: Une brique, deux tours identiques montées à part, une brique posée dessus.
SOURCE = f"""0 FILE portique.ldr
0 Portique
1 4 0 -24 0 {IDENTITY} 3001.dat
0 STEP
1 14 30 -32 10 {IDENTITY} tour.ldr
1 14 -30 -32 10 {IDENTITY} tour.ldr
0 STEP
1 1 0 -72 0 {IDENTITY} 3001.dat
0 FILE tour.ldr
0 Tour
1 16 0 0 0 {IDENTITY} 3024.dat
1 16 0 -8 0 {IDENTITY} 3024.dat
0 STEP
1 16 0 -16 0 {IDENTITY} 3024.dat
"""


@pytest.fixture(scope="module")
def library(tmp_path_factory: pytest.TempPathFactory) -> LDrawLibrary:
    """Bibliothèque minuscule : des boîtes à la taille des vraies pièces."""
    root = tmp_path_factory.mktemp("ldraw")
    for folder in ("parts", "p"):
        (root / folder).mkdir()
    faces = [
        "-1 0 -1 1 0 -1 1 0 1 -1 0 1", "-1 1 -1 1 1 -1 1 1 1 -1 1 1",
        "-1 0 -1 1 0 -1 1 1 -1 -1 1 -1", "-1 0 1 1 0 1 1 1 1 -1 1 1",
        "-1 0 -1 -1 0 1 -1 1 1 -1 1 -1", "1 0 -1 1 0 1 1 1 1 1 1 -1",
    ]  # fmt: skip
    (root / "p/box.dat").write_text(
        "0 !LDRAW_ORG Primitive\n" + "".join(f"4 16 {face}\n" for face in faces)
    )
    sizes = {"3001": (40, 24, 20), "3003": (20, 24, 20), "3024": (10, 8, 10)}
    for part, (x, y, z) in sizes.items():
        (root / f"parts/{part}.dat").write_text(
            f"0 {part}\n0 !LDRAW_ORG Part\n1 16 0 0 0 {x} 0 0 0 {y} 0 0 0 {z} box.dat\n"
        )
    return LDrawLibrary(root)


@pytest.fixture
def scene(library: LDrawLibrary) -> Scene:
    return Scene(read_model(SOURCE, "essai", library).model, library)


@pytest.fixture
def plan(scene: Scene, library: LDrawLibrary) -> Plan:
    return make_plan(scene, read_structure(SOURCE, scene.model, scene.matrices, library))


@pytest.fixture
def project(
    settings: Settings, library: LDrawLibrary, monkeypatch: pytest.MonkeyPatch
) -> tuple[Store, Version]:
    monkeypatch.setenv("BRICK_FACTORY_LDRAW_LIBRARY", str(library.root))
    get_settings.cache_clear()
    store = Store(get_settings())
    store.create_project("Portique")
    model = read_model(SOURCE, "essai", library).model
    ldraw = model.to_ldraw(library)
    return store, store.add_version("portique", model, ldraw, files={"source.mpd": SOURCE})


def _wall(rows: int) -> list[Brick]:
    """Mur en quinconce : 2 briques 2×4 par rang, décalées de 2 tenons."""
    return [
        Brick(part="3001", x=4 * n + 2 * (row % 2), z=3 * row)
        for row in range(rows)
        for n in range(2)
    ]


# --- Ordre et découpage --------------------------------------------------------------


def test_author_structure_is_kept(scene: Scene, plan: Plan) -> None:
    main, tower = plan.sections
    assert (main.letter, tower.letter, tower.count) == ("", "A", 2)
    assert len(tower.steps) == 2
    # Les deux tours se montent avant d'être posées.
    labels = [plan.label(*ref) for ref in plan.flow]
    assert labels == ["1", "A1", "A2", "2", "3"]
    assert [len(sub) for sub in main.steps[1].subs] == [3, 3]
    result = replay(scene, plan)
    assert result.ok
    assert result.placed == result.pieces == 8


def test_only_identical_subassemblies_are_twins(library: LDrawLibrary) -> None:
    other = SOURCE.replace("1 14 -30", "1 2 -30")  # l'autre tour est verte
    scene = Scene(read_model(other, "essai", library).model, library)
    plan = make_plan(scene, read_structure(other, scene.model, scene.matrices, library))
    assert [(s.letter, s.count) for s in plan.sections] == [("", 1), ("A", 1), ("B", 1)]
    assert replay(scene, plan).ok


def test_generated_wall_goes_up_in_small_steps(library: LDrawLibrary) -> None:
    bricks = _wall(6)
    # Donnée à l'envers : l'ordre vient du calcul, pas du fichier.
    scene = Scene(place("Mur", bricks[::-1]), library)
    plan = make_plan(scene, max_pieces=2)
    assert replay(scene, plan).ok
    steps = [plan.sections[s].steps[k] for s, k in plan.flow]
    assert all(1 <= len(step.pieces) <= 2 for step in steps)
    heights = [scene.model.bricks[step.pieces[0]].z for step in steps]
    assert heights == sorted(heights)
    assert {step.direction for step in steps} == {"top"}


def test_replay_finds_a_bad_booklet(scene: Scene, plan: Plan) -> None:
    broken = plan.model_copy(deep=True)
    main = broken.sections[0]
    main.steps[0], main.steps[2] = main.steps[2], main.steps[0]
    result = replay(scene, broken)
    assert not result.ok
    assert result.blocked  # la brique du dessous ne peut plus venir d'en haut

    lost = plan.model_copy(deep=True)
    lost.sections[0].steps[2].pieces *= 2
    lost.sections[0].steps[2].ways *= 2
    lost.sections[0].steps[0].pieces, lost.sections[0].steps[0].ways = [], []
    lost.sections[0].steps.pop(0)
    lost.flow = [(0, 0), (1, 0), (1, 1), (0, 1)]
    result = replay(scene, lost)
    assert result.missing == [1]
    assert result.repeated == [8]


def test_adjustments(library: LDrawLibrary) -> None:
    scene = Scene(place("Mur", _wall(4)), library)
    plan = make_plan(scene, max_pieces=2)
    count = len(plan.flow)
    first = plan.sections[0].steps[0].pieces
    adjust(plan, [Adjustment(step="1", action="split", azimuth=None, from_below=False)])
    assert len(plan.flow) == count + 1
    assert [plan.sections[0].steps[k].pieces for k in (0, 1)] == [first[:1], first[1:]]
    assert replay(scene, plan).ok
    adjust(plan, [Adjustment(step="1", action="merge", azimuth=None, from_below=False)])
    assert len(plan.flow) == count
    assert plan.sections[0].steps[0].pieces == first
    assert replay(scene, plan).ok

    adjust(plan, [Adjustment(step="2", action="turn", azimuth=200, from_below=True)])
    turned = plan.sections[0].steps[1]
    assert (turned.azimuth, turned.elevation) == (200, -HOME.elevation)
    adjust(plan, [Adjustment(step="2", action="reset_view", azimuth=None, from_below=False)])
    assert turned.view == HOME

    with pytest.raises(BrickFactoryError, match="étape inconnue"):
        adjust(plan, [Adjustment(step="99", action="split", azimuth=None, from_below=False)])


# --- Dessin --------------------------------------------------------------------------


def test_picture_shows_the_part_in_its_color(scene: Scene) -> None:
    from brick_factory.instructions.render import Canvas

    items = scene.items([0], np.eye(4))
    canvas = Canvas.around(scene.renderer, HOME, 1.0, items)
    canvas.add(items)
    picture = canvas.picture()
    solid = picture.alpha > 0.9
    assert solid.mean() > 0.3
    red, green, blue = picture.rgb[solid].mean(axis=0)
    assert red > 2 * max(green, blue)
    assert canvas.visible(items)[0] == pytest.approx(1, abs=0.05)


# --- Fichiers ------------------------------------------------------------------------


def test_exported_ldraw_is_the_same_model(scene: Scene, plan: Plan, library: LDrawLibrary) -> None:
    from brick_factory.instructions.export import to_mpd

    adjust(plan, [Adjustment(step="2", action="turn", azimuth=128, from_below=False)])
    text = to_mpd(scene, plan, (11.69, 8.27))
    assert "0 FILE sous-ensemble-a.ldr" in text
    assert text.count("sous-ensemble-a.ldr\n") >= 3  # deux poses et le sous-modèle
    # Sans END, la vue tournée durerait jusqu'à la fin.
    assert text.index("REL") < text.index("0 ROTSTEP END")

    def content(source_scene: Scene) -> list[tuple[Any, ...]]:
        return sorted(
            (b.ldraw_id, b.color_code, *np.round(m, 1).ravel().tolist())
            for b, m in zip(source_scene.model.bricks, source_scene.matrices, strict=True)
        )

    again = Scene(read_model(text, "relu", library).model, library)
    assert content(again) == content(scene)


def test_build_keeps_adjustments(project: tuple[Store, Version], library: LDrawLibrary) -> None:
    store, version = project
    before = store.current_digest(version)
    seen: list[tuple[int, int]] = []
    notice = notices.build(
        store, version, library, page_format="A5", progress=lambda *n: seen.append(n)
    )
    assert notice.replay.ok
    assert (notice.steps, notice.subassemblies) == (5, 1)
    assert Path(notice.pdf).read_bytes().startswith(b"%PDF")
    assert seen[-1] == (notice.pages, notice.pages)
    assert set(notice.step_pages) == {"1", "2", "3", "A1", "A2"}
    # La version elle-même, et donc une validation, ne bouge pas.
    assert store.current_digest(version) == before

    turn = Adjustment(step="3", action="turn", azimuth=128, from_below=False)
    changed = notices.build(store, version, library, adjustments=[turn])
    assert changed.changes == ["vue de l'étape 3 changée"]
    assert changed.page_format == "A5"
    notices.build(store, version, library)
    kept = notices.load_plan(store, version)
    assert kept is not None
    assert kept.sections[0].steps[2].azimuth == 128
    notices.build(store, version, library, restart=True)
    fresh = notices.load_plan(store, version)
    assert fresh is not None
    assert fresh.sections[0].steps[2].view == HOME


def test_build_refusals(project: tuple[Store, Version], library: LDrawLibrary) -> None:
    store, version = project
    with pytest.raises(BrickFactoryError, match="bf setup ldraw"):
        notices.build(store, version, None)
    with pytest.raises(BrickFactoryError, match="format inconnu"):
        notices.build(store, version, library, page_format="A3")
    split = Adjustment(step="1", action="split", azimuth=None, from_below=False)
    with pytest.raises(BrickFactoryError, match="déjà faite"):
        notices.build(store, version, library, adjustments=[split])


def test_loose_parts_have_no_booklet(
    project: tuple[Store, Version], library: LDrawLibrary, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from brick_factory.sources import set_import

    board = SimpleNamespace(layout="parts", set_number="123-1")
    monkeypatch.setattr(set_import, "load_check", lambda *_: board)
    with pytest.raises(BrickFactoryError, match="Notice officielle"):
        notices.build(*project, library)


# --- Commande, Claude, visionneuse ---------------------------------------------------


def test_viewer_reads_the_booklet(project: tuple[Store, Version], library: LDrawLibrary) -> None:
    store, version = project
    client = TestClient(create_app(store.settings), base_url="http://127.0.0.1:8765")
    url = "/api/projects/portique/versions/1/instructions"
    assert client.get(url).json() == {"steps": []}
    assert client.get(f"{url}.pdf").status_code == 404

    notices.build(store, version, library)
    data = client.get(url).json()
    steps = data["steps"]
    assert [s["label"] for s in steps] == ["1", "A1", "A2", "2", "3"]
    assert steps[1]["parts"][0]["count"] == 4  # deux plaques, pour deux tours
    assert steps[2]["shown"] == [*steps[1]["added"], *steps[2]["added"]]
    assert steps[3]["subassembly"] == {"letter": "A", "count": 2}
    assert sorted(steps[-1]["shown"]) == list(range(8))
    # Une pièce vient d'en haut : Y négatif dans le fichier LDraw. Les tours arrivent d'un bloc.
    assert steps[0]["moves"] == [{"pieces": [0], "from": [0, -1, 0]}]
    assert [len(move["pieces"]) for move in steps[3]["moves"]] == [3, 3]
    (bag,) = data["bags"]
    assert (bag["first"], bag["pieces"]) == (0, 8)
    assert sorted(row["count"] for row in bag["parts"]) == [1, 1, 6]
    np.testing.assert_allclose(steps[0]["turn"], np.eye(3).ravel(), atol=1e-9)
    assert steps[0]["look"][1] == pytest.approx(-0.5)  # vue plongeante de 30°
    pdf = client.get(data["pdf"])
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF")


def test_bags_hold_every_piece_once(
    settings: Settings, library: LDrawLibrary, monkeypatch: pytest.MonkeyPatch
) -> None:
    from brick_factory.instructions import layout

    monkeypatch.setattr(layout, "_LOTS_FROM", 20)
    monkeypatch.setattr(layout, "_LOT_SIZE", 10)
    store = Store(settings)
    store.create_project("Mur")
    model = place("Mur", _wall(15), library)
    version = store.add_version("mur", model, model.to_ldraw(library))
    notice = notices.build(store, version, library)
    data = notices.describe(store, version)
    bags = data["bags"]
    assert len(bags) == notice.lots == 3
    assert sum(bag["pieces"] for bag in bags) == 30
    assert all(bag["pieces"] == sum(row["count"] for row in bag["parts"]) for bag in bags)
    # Chaque sachet commence là où ses étapes commencent.
    firsts = [next(n for n, s in enumerate(data["steps"]) if s["bag"] == b["number"]) for b in bags]
    assert firsts == [bag["first"] for bag in bags]


def test_command_line(project: tuple[Store, Version]) -> None:
    from brick_factory.cli import app

    result = CliRunner().invoke(app, ["notice", "portique", "--format", "screen"])
    assert result.exit_code == 0, result.output
    assert "5 étapes" in result.output
    assert CliRunner().invoke(app, ["notice", "inconnu"]).exit_code == 1


def test_claude_builds_and_opens_a_booklet(
    project: tuple[Store, Version], monkeypatch: pytest.MonkeyPatch
) -> None:
    from mcp.server.mcpserver.exceptions import ToolError

    from brick_factory.api import launcher
    from brick_factory.mcp_server.server import mcp

    def use(tool: str, **arguments: Any) -> dict[str, Any]:
        result = asyncio.run(mcp.call_tool(tool, arguments))
        data: dict[str, Any] = result.structured_content  # type: ignore[union-attr,assignment]
        return data

    monkeypatch.setattr(launcher, "show", lambda _: {})
    store, version = project
    assert use("instructions_status", project="portique")["status"] == "none"
    with pytest.raises(ToolError, match="instructions_build"):
        use("preview_open", project="portique", mode="instructions")

    built = use("instructions_build", project="portique")  # autre programme, attendu ici
    assert built["status"] == "ready", built
    assert (built["steps"], built["replay"]) == (5, "ok")
    use("preview_open", project="portique", mode="instructions", step="a2")
    assert store.view()["step"] == "A2"

    with pytest.raises(ToolError, match="étape inconnue"):
        use(
            "instructions_build",
            project="portique",
            adjustments=[{"step": "42", "action": "split"}],
        )
    # Un calcul coupé net est annoncé, pas attendu sans fin.
    notices.track(store, version, pid=2**22 + 1)
    assert use("instructions_status", project="portique")["status"] == "failed"


def test_scale_stays_the_same_within_a_lot_and_never_grows(
    library: LDrawLibrary, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from brick_factory.instructions import layout

    monkeypatch.setattr(layout, "_LOTS_FROM", 20)
    monkeypatch.setattr(layout, "_LOT_SIZE", 20)
    scene = Scene(place("Mur", _wall(60)), library)
    plan = make_plan(scene, max_pieces=4)
    writer = layout._Writer(scene, plan, tmp_path / "x.pdf", layout.FORMATS["A4"])
    writer.pages()
    lots: dict[int, set[float]] = {}
    for ref in plan.flow:
        lots.setdefault(writer._lot_of[ref], set()).add(writer.scale(*ref))
    assert len(lots) > 2
    assert all(len(scales) == 1 for scales in lots.values())
    ordered = [lots[n].pop() for n in sorted(lots)]
    assert ordered == sorted(ordered, reverse=True)
    assert ordered[0] > ordered[-1]
