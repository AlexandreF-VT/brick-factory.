"""Sets géants : forme creuse, sections, solidité, et parcours complet sur un petit arbre."""

import asyncio
import json
import math
import time
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from brick_factory import giants
from brick_factory.api.app import create_app
from brick_factory.checks import solidity
from brick_factory.checks.assembly import assemble
from brick_factory.checks.stability import stability
from brick_factory.config import Settings
from brick_factory.engine import giant
from brick_factory.engine.sketch import Volume, build
from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.mcp_server.server import mcp
from brick_factory.project.model import place
from brick_factory.project.store import Store

VIEWER = {"X-Brick-Factory": "viewer"}


def _box(wide: float, deep: float, height: float, **options: Any) -> giant.Body:
    """Boîte droite, en mètres."""
    return giant.build_body(
        build([Volume(shape="box", size=(wide, deep, height))]), height, **options
    )


@pytest.fixture(scope="module")
def small_tree() -> giant.Body:
    return giant.build_body(build(giant.tree(1.2)), 1.2, frame=True)


# --- Forme et sections ----------------------------------------------------------------------


def test_a_box_is_hollow_and_weighs_its_walls() -> None:
    body = _box(0.64, 0.64, 0.96, frame=False)
    assert body.size == (80, 80, 100)
    # Parois de 2 tenons, dessus et dessous de 2 briques.
    assert len(body.cells) == 80 * 80 * 100 - 76 * 76 * 96
    assert body.weight_kg == pytest.approx(len(body.cells) * giant.CELL_G / 1000)


def test_height_and_width_are_limited() -> None:
    with pytest.raises(BrickFactoryError, match="choisir entre"):
        _box(1, 1, 12)
    with pytest.raises(BrickFactoryError, match="trop grand"):
        _box(40, 40, 6)


def test_every_cell_has_a_section_linked_to_the_ground(small_tree: giant.Body) -> None:
    body = small_tree
    assert set(np.unique(body.section)) == set(range(body.sections))
    low, high = (
        np.array([pick(body.cells[body.section == n][:, 2]) for n in range(body.sections)])
        for pick in (np.min, np.max)
    )
    assert (high - low < 2 * giant.STOREY).all()
    # Par les tenons et les briques communes, on va du sol à chaque bloc.
    made = solidity.blocks(body)
    reached = set(made.ground.a.tolist())
    links = [
        pair
        for faces in made.faces
        for pair, bonded in zip(zip(faces.a, faces.b, strict=True), faces.bonded, strict=True)
        if faces.axis == 2 or bonded
    ]
    for _ in range(len(made.mass)):
        more = {int(b) for a, b in links if a in reached} | {
            int(a) for a, b in links if b in reached
        }
        if more <= reached:
            break
        reached |= more
    assert len(reached) == len(made.mass)


def test_the_mast_stays_inside(small_tree: giant.Body) -> None:
    mast = small_tree.mast
    assert mast is not None and mast.arms
    full = {tuple(c) for c in small_tree.cells.tolist()}
    assert not [z for z in range(mast.top) if (mast.x, mast.y, z) in full]
    assert all(arm.cell in full or arm.rods for arm in mast.arms)


def test_a_section_becomes_sound_bricks(small_tree: giant.Body) -> None:
    sizes = np.bincount(small_tree.section)
    number = int(np.argsort(sizes)[len(sizes) // 2]) + 1
    bricks, _ = giant.section_bricks(small_tree, number)
    graph = assemble(place("section", bricks))
    assert not graph.collisions
    with pytest.raises(BrickFactoryError, match="inconnue"):
        giant.section_bricks(small_tree, 0)


# --- Solidité --------------------------------------------------------------------------------


@pytest.mark.parametrize(("reach", "thick"), [(8, 4), (16, 4), (24, 8)])
def test_blocks_agree_with_the_brick_by_brick_check(reach: int, thick: int) -> None:
    """Un T de 54 briques de haut : le calcul par blocs ne doit pas être optimiste."""
    high, slab = 54 * 9.6, thick * 9.6
    shape = [
        Volume(shape="box", size=(64, 32, high)),
        Volume(shape="box", size=(64 + 16 * reach, 32, slab), at=(0, 0, high - slab)),
    ]
    body = giant.build_body(build(shape), high / 1000, wall=6, frame=False, color="rouge")
    body.section[:] = 0
    found = solidity.balance(solidity.blocks(body, 8, 4)).load
    bricks, _ = giant.section_bricks(body, 1)
    exact = stability(assemble(place("console", bricks)), 30)
    assert found is not None and exact.load
    assert found >= 0.85 * exact.load


def test_push_follows_the_rules() -> None:
    tall = _box(1, 1, 6, frame=False)
    inside, outside = solidity.push(tall, "intérieur"), solidity.push(tall, "extérieur")
    assert inside.force_n == pytest.approx(125 * 4 + 63 * 2, rel=0.01)
    assert outside.force_n == pytest.approx(800 * 6, rel=0.01)
    assert outside.moment_nm == pytest.approx(800 * 6 * 3, rel=0.01)
    # Une colonne étroite : c'est la bousculade de 1 kN à 1 m qui compte.
    assert solidity.push(_box(0.2, 0.2, 3, frame=False), "intérieur").moment_nm == 1000


def test_steel_tube_values() -> None:
    tube = next(t for t in solidity.TUBES if t.outer == 48.3)
    assert tube.kg_per_m == pytest.approx(3.56, abs=0.01)  # EN 10255
    assert tube.inertia / 1e4 == pytest.approx(11.6, abs=0.1)  # cm⁴


def test_a_wide_box_holds_alone_and_a_thin_one_tips() -> None:
    wide, *_ = solidity.assess(_box(0.5, 0.5, 0.6, frame=False), "briques", "intérieur")
    assert wide.holds and wide.base_m == 0 and wide.frame is None
    # Penché de 10°, avec un poids au milieu : le socle demandé suit la hauteur.
    thin, *_ = solidity.assess(_box(0.12, 0.12, 1.5, frame=False), "briques", "intérieur")
    assert thin.base_m >= 2 * 0.75 * math.tan(math.radians(10))


def test_an_overhang_is_refused_without_a_frame(small_tree: giant.Body) -> None:
    shape = [
        Volume(shape="box", size=(0.2, 0.2, 1.5)),
        Volume(shape="box", size=(1.4, 0.3, 0.2), at=(0, 0, 1.3)),
    ]
    bare = giant.build_body(build(shape), 1.5, frame=False)
    found, _, efforts = solidity.assess(bare, "briques", "intérieur")
    assert not found.holds and found.load is not None and found.load > 0.5
    assert efforts.max() == pytest.approx(found.load, rel=0.01)
    framed, *_ = solidity.assess(small_tree, "armature", "intérieur")
    assert framed.holds, framed.problems
    assert framed.frame is not None and framed.frame.stress <= 1 and framed.tipping >= 1.499


# --- Parcours ----------------------------------------------------------------------------------


@pytest.fixture
def store(settings: Settings) -> Store:
    return Store(settings)


@pytest.fixture
def client(settings: Settings) -> TestClient:
    return TestClient(create_app(settings), base_url="http://127.0.0.1:8765")


def test_app_makes_a_giant(client: TestClient, store: Store) -> None:
    wish = {"name": "Petit chêne", "height_m": 0.6, "tree": {"spread": 0.5}}
    assert client.post("/api/giants", json=wish).status_code == 403
    begun = client.post("/api/giants", json=wish, headers=VIEWER).json()
    assert begun["id"] == "petit-chene"
    url = "/api/giants/petit-chene"
    for _ in range(300):
        if (found := client.get(url).json())["status"] != "running":
            break
        time.sleep(0.2)
    assert (found["status"], found.get("error")) == ("done", None)
    assert found["solidity"]["holds"], found["solidity"]["problems"]
    assert found["size_m"][2] == pytest.approx(0.6, abs=0.01)
    assert sum(one["kg"] for one in found["sections"]) == pytest.approx(found["kg"], abs=0.1)
    assert client.get("/api/giants").json()[0]["holds"] is True
    assert client.get(f"{url}/view").json()["places"]
    plan = client.get(f"{url}/plan.csv").content.decode("utf-8-sig")
    assert len(plan.splitlines()) > len(found["sections"])

    # Une section devient une version ordinaire ; redemandée, elle n'est pas refaite.
    number = min(found["sections"], key=lambda one: one["kg"])["number"]
    assert client.post(f"{url}/sections/{number}").status_code == 403
    made = client.post(f"{url}/sections/{number}", headers=VIEWER).json()
    assert client.post(f"{url}/sections/{number}", headers=VIEWER).json()["version"] == 1
    assert store.version(made["project"], 1).bricks > 0
    assert client.get(url).json()["made"][str(number)]["version"] == 1
    assert client.post(f"{url}/sections/9999", headers=VIEWER).is_error

    status = asyncio.run(mcp.call_tool("giant_status", {"name": "Petit chêne"}))
    summary = json.loads(status.content[0].text)  # type: ignore[union-attr]
    assert summary["holds"] and summary["sections_made"] == 1
    assert len(json.dumps(summary)) < 4000

    assert client.delete(url).status_code == 403
    client.delete(url, headers=VIEWER)
    assert client.get("/api/giants").json() == []
    assert store.version(made["project"], 1).bricks > 0


def test_a_volume_is_enlarged(store: Store) -> None:
    """Le calcul, sans passer par un autre programme : mêmes étapes que ``bf giant run``."""
    folder = store.settings.projects_dir / "_geants" / "cube"
    folder.mkdir(parents=True)
    wish = giants.Wish(
        name="Cube", height_m=0.6, volumes=[Volume(shape="box", size=(10, 10, 10), color="rouge")]
    )
    (folder / "demande.json").write_text(wish.model_dump_json(exclude_none=True))
    report = giants.run(store, "cube")
    assert report["size_m"] == pytest.approx((0.6, 0.6, 0.6), abs=0.01)
    assert report["solidity"]["structure"] == "briques"
    assert [c["name"] for c in report["colors"]] == ["rouge"]


def test_bad_wishes_are_refused(store: Store) -> None:
    with pytest.raises(BrickFactoryError, match="une seule forme"):
        giants.start(store, giants.Wish(name="a", height_m=2, tree=giants.Tree(), file="b.stl"))
    with pytest.raises(BrickFactoryError):
        giants.start(
            store, giants.Wish(name="a", height_m=2, tree=giants.Tree(accent="couleur-inconnue"))
        )
    with pytest.raises(NotFoundError):
        giants.state(store, "absent")
    assert giants.listing(store.settings) == []
