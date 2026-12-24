import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("rebrickable")

from brick_factory.config import Settings
from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.mcp_server.server import mcp
from brick_factory.project.edit import Edit, Selection, apply_edits
from brick_factory.project.model import place
from brick_factory.project.store import Store
from brick_factory.sources.ldraw_geometry import LDrawLibrary
from brick_factory.sources.set_import import import_set, set_version
from brick_factory.sources.set_sections import (
    Section,
    _title,
    extract,
    list_sections,
    make_part,
    read_sections,
)

from .test_set_import import I, library, ready  # noqa: F401

WALL = "\n".join(f"1 16 40 {-24 * n} 20 {I} 3001.dat" for n in range(1, 4))
SOURCE = f"""0 FILE 9001 - Main.ldr
0 Main
1 4 0 0 0 {I} 9001 - ship.ldr
0 STEP
1 7 200 0 0 {I} 9001 - Pilot.ldr
0 FILE 9001 - Ship.ldr
0 9001 - Ship
{WALL}
0 STEP
1 16 0 -72 0 {I} 9001 - wing.ldr
1 7 100 -72 0 {I} 9001 - wing.ldr
1 16 0 -200 0 {I} 9001 - tiny.ldr
0 FILE 9001 - Wing.ldr
0 Name: wing.ldr
{WALL}
0 FILE 9001 - Pilot.ldr
0 Pilot
{WALL}
0 FILE 9001 - Tiny.ldr
0 Tiny
1 16 40 -24 20 {I} 3001.dat
"""


@pytest.fixture
def project(ready: Settings, library: LDrawLibrary, tmp_path: Path) -> str:  # noqa: F811
    path = tmp_path / "set.mpd"
    path.write_text(SOURCE, encoding="utf-8")
    return import_set("9001", Store(ready), library, file=path).version.project_id


def test_sections_of_a_set(library: LDrawLibrary) -> None:  # noqa: F811
    found = read_sections(SOURCE, library)
    # « Tiny » n'a qu'une pièce : elle n'est pas proposée, mais compte dans le vaisseau.
    assert [(s.number, s.name, s.pieces, s.copies, s.inside) for s in found] == [
        (1, "Ship", 10, 1, None),
        (2, "wing", 3, 2, 1),
        (3, "Pilot", 3, 1, None),
    ]
    assert found[0].color == "4"


def test_extract_keeps_what_the_part_contains(library: LDrawLibrary) -> None:  # noqa: F811
    ship = read_sections(SOURCE, library)[0]
    text = extract(SOURCE, ship)
    assert text.startswith("0 FILE 9001 - ship.ldr\n")
    assert "wing.ldr" in text and "tiny.ldr" in text and "pilot" not in text.lower()
    # La couleur donnée par le modèle principal est écrite dans la partie.
    assert text.count(f"1 4 40 -24 20 {I} 3001.dat") == 1


def test_make_part(ready: Settings, library: LDrawLibrary, project: str) -> None:  # noqa: F811
    store = Store(ready)
    done = make_part(store, library, project, "ship")
    assert done.version.project_id != project
    assert done.version.bricks == 10
    assert sorted({b.color_code for b in done.model.bricks}) == [4, 7]
    assert store.load_files(done.version, ["source.mpd"])
    assert store.project(project).latest == 1
    # Refaire la même partie ne crée pas de version.
    assert make_part(store, library, project, "1").version.number == 1
    # Le set entier reste celui que donne son numéro, même si la partie est plus récente.
    assert set_version("9001", store, library).project_id == project
    # Une partie peut être divisée à son tour.
    wing = make_part(store, library, done.version.project_id, "wing")
    assert wing.version.bricks == 3
    assert any("2 fois" in w for w in wing.warnings)


def test_unknown_or_unclear_names(
    ready: Settings,  # noqa: F811
    library: LDrawLibrary,  # noqa: F811
    project: str,
) -> None:
    store = Store(ready)
    with pytest.raises(NotFoundError, match="1 Ship, 2 wing, 3 Pilot"):
        make_part(store, library, project, "moteur")
    with pytest.raises(NotFoundError, match="plusieurs parties"):
        make_part(store, library, project, "i")
    store.create_project("maison")
    with pytest.raises(BrickFactoryError):
        list_sections(store, library, "maison")


def test_edits_made_after_the_import_are_announced(
    ready: Settings,  # noqa: F811
    library: LDrawLibrary,  # noqa: F811
    project: str,
) -> None:
    store = Store(ready)
    model = store.load_model(store.version(project))
    edit = Edit(action="delete", select=Selection(pieces=[1]))  # type: ignore[call-arg]
    changed = place(model.title, apply_edits(model, [edit], library)[0], library, library.root)
    store.add_version(project, changed, changed.to_ldraw(library), "retouche")
    done = make_part(store, library, project, "Ship")
    assert done.version.bricks == 10
    assert any("telle qu'importée" in w for w in done.warnings)


def test_a_flat_board_has_no_parts(ready: Settings, library: LDrawLibrary) -> None:  # noqa: F811
    from brick_factory.sources import omr

    def absent(*_: Any) -> omr.Found:
        raise NotFoundError("absent de l'OMR")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(omr, "fetch", absent)
        board = import_set("9001", Store(ready), library).version
    with pytest.raises(BrickFactoryError, match="planche de pièces"):
        list_sections(Store(ready), library, board.project_id)


def test_long_names_stay_apart() -> None:
    from brick_factory.project.store import slugify

    whole = "76968-1 Dinosaur Fossils: Tyrannosaurus Rex Skeleton With A Very Long Name"
    ids = {
        slugify(_title(whole, Section(n, f"{side} arm", "", "16", 5, 1, [], None)))
        for n, side in enumerate(("Left", "Right"), start=1)
    }
    assert len(ids) == 2
    assert all(i.startswith("76968-1-") and i.endswith("-arm") for i in ids)
    long = {
        slugify(_title(whole, Section(n, "Same beginning " * 5 + str(n), "", "16", 5, 1, [], None)))
        for n in (1, 2)
    }
    assert len(long) == 2


def test_tool(ready: Settings, project: str) -> None:  # noqa: F811
    listed = _use(project=project)
    assert listed["parts_count"] == 3
    assert listed["parts"][1] == {
        "number": 2, "name": "wing", "pieces": 3, "colors": ["rouge"], "copies": 2, "inside": 1,
    }  # fmt: skip
    done = _use(project=project, part="Ship")
    assert done["bricks_count"] == 10
    assert done["check"]["pieces"] == 10


def _use(**arguments: Any) -> dict[str, Any]:
    result = asyncio.run(mcp.call_tool("set_part", arguments))
    return json.loads(result.content[0].text)  # type: ignore[union-attr, no-any-return]
