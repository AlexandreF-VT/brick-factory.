"""Lecture d'un modèle LDraw complet (sous-modèles, étapes, pièces inclinées ou embarquées)."""

from pathlib import Path

import numpy as np
import pytest

from brick_factory.errors import BrickFactoryError
from brick_factory.project.model import Brick, BrickModel, place
from brick_factory.sources.ldraw_geometry import LDrawLibrary
from brick_factory.sources.ldraw_model import read_model
from brick_factory.sources.ldraw_pack import pack

pytest.importorskip("ldraw")

IDENTITY = "1 0 0 0 1 0 0 0 1"
BOX = "4 16 -1 {0} -1 1 {0} -1 1 {0} 1 -1 {0} 1"


def _box(half_x: float, height: float, half_z: float) -> str:
    """Boîte dont le dessus est en Y = 0 (dessous en Y = height)."""
    return f"1 16 0 0 0 {half_x} 0 0 0 {height} 0 0 0 {half_z} box.dat\n"


@pytest.fixture
def library(tmp_path: Path) -> LDrawLibrary:
    for sub in ("parts", "p"):
        (tmp_path / sub).mkdir()
    (tmp_path / "p/box.dat").write_text(
        "0 !LDRAW_ORG Primitive\n" + BOX.format(0) + "\n" + BOX.format(1) + "\n"
    )
    parts = {
        "3001": "0 Brick  2 x  4\n0 !LDRAW_ORG Part\n" + _box(40, 24, 20),
        "3024": "0 Plate  1 x  1\n0 !LDRAW_ORG Part\n" + _box(10, 8, 10),
        "9100a": "0 Machin sans rainure\n0 !LDRAW_ORG Part\n" + _box(20, 8, 10),
        "9100": f"0 ~Moved to 9100a\n0 !LDRAW_ORG Part\n1 16 0 0 0 {IDENTITY} 9100a.dat\n",
        # Déplacée avec un quart de tour.
        "9101": "0 ~Moved to 9100a\n0 !LDRAW_ORG Part\n1 16 0 0 0 0 0 1 0 1 0 -1 0 0 9100a.dat\n",
    }
    for name, text in parts.items():
        (tmp_path / f"parts/{name}.dat").write_text(text)
    return LDrawLibrary(tmp_path)


def _mpd(*sections: tuple[str, str]) -> str:
    return "\n".join(f"0 FILE {name}\n0 {name}\n{body}\n" for name, body in sections)


def _placements(ldraw: str) -> list[tuple[str, int, np.ndarray]]:
    rows = []
    for line in ldraw.split("0 FILE", 1)[0].splitlines():
        fields = line.split(maxsplit=14)
        if fields and fields[0] == "1":
            rows.append((fields[14], int(fields[1]), np.array(fields[2:14], dtype=float)))
    return rows


def test_grid_bricks_become_editable(library: LDrawLibrary) -> None:
    source = (
        f"0 Essai\n1 4 40 -24 20 {IDENTITY} 3001.dat\n0 STEP\n1 1 10 -32 10 {IDENTITY} 3024.dat\n"
    )
    model = read_model(source, "essai", library).model
    first, second = model.bricks
    assert (first.part, first.color_name, first.transform) == ("brick_2x4", "rouge", None)
    assert (first.x, first.y, first.z, first.size) == (0, 0, 0, (4, 2))
    assert (second.x, second.y, second.z, second.step) == (0, 0, 3, 2)


def test_every_position_is_kept(library: LDrawLibrary) -> None:
    tilted = "0.819152 0 0.573576 0 1 0 -0.573576 0 0.819152"
    lines = [
        f"1 4 40 -24 20 {IDENTITY} 3001.dat",
        "1 1 -30 -8 50 0 0 1 0 1 0 -1 0 0 3001.dat",
        f"1 14 1234.5678 -80.25 8 {tilted} 3024.dat",
        "1 14 0 0 0 1 0 0 0 0 -1 0 1 0 3024.dat",
    ]
    model = read_model("\n".join(lines), "essai", library).model
    kept = _placements(model.to_ldraw(library))
    for line, (name, color, numbers) in zip(lines, kept, strict=True):
        fields = line.split(maxsplit=14)
        assert (name, color) == (fields[14], int(fields[1]))
        np.testing.assert_allclose(numbers, np.array(fields[2:14], dtype=float), atol=2e-3)
    assert [b.transform is None for b in model.bricks] == [True, True, False, False]


def test_submodels_colors_and_steps(library: LDrawLibrary) -> None:
    source = _mpd(
        (
            "main.ldr",
            f"1 4 0 0 0 {IDENTITY} 3001.dat\n0 STEP\n"
            f"1 14 100 0 0 {IDENTITY} roue.ldr\n1 0 0 -24 0 {IDENTITY} 3001.dat",
        ),
        (
            "roue.ldr",
            f"1 16 10 0 10 {IDENTITY} 3024.dat\n0 STEP\n1 2 10 -8 10 {IDENTITY} 3024.dat",
        ),
    )
    model = read_model(source, "essai", library).model
    # Le sous-modèle se monte d'abord, étape par étape, puis la suite du modèle.
    assert [(b.ldraw_id, b.color_code, b.step) for b in model.bricks] == [
        ("3001", 4, 1),
        ("3024", 14, 2),
        ("3024", 2, 3),
        ("3001", 0, 4),
    ]
    assert model.bricks[1].x == 5


def test_moved_parts_follow_their_new_number(library: LDrawLibrary) -> None:
    source = f"1 4 0 0 0 {IDENTITY} 9100.dat\n1 4 0 0 0 {IDENTITY} 9101.dat"
    model = read_model(source, "essai", library).model
    assert {b.ldraw_id for b in model.bricks} == {"9100a"}
    assert model.bricks[0].name == "Machin sans rainure"
    assert [b.size for b in model.bricks] == [(2, 1), (1, 2)]


def test_embedded_part_and_flexible_hose(library: LDrawLibrary) -> None:
    source = _mpd(
        (
            "main.ldr",
            f"1 4 0 0 0 {IDENTITY} 77 - 9200.dat\n1 0 0 0 0 {IDENTITY} 77 - Tuyau.ldr",
        ),
        ("77 - 9200.dat", "0 !LDRAW_ORG Unofficial_Part\n" + _box(10, 8, 10)),
        (
            "77 - Tuyau.ldr",
            "0 !LDRAW_ORG Model\n0 !LDCAD CONTENT [type=path]\n"
            f"1 16 0 0 0 {IDENTITY} 3024.dat\n1 16 0 8 0 {IDENTITY} 3024.dat",
        ),
    )
    model = read_model(source, "essai", library).model
    assert len(model.bricks) == 2  # le tuyau compte pour une seule pièce
    assert [b.flexible for b in model.bricks] == [False, True]
    assert set(model.embedded) == {"77 - 9200.dat", "77 - tuyau.dat"}

    packed = pack(model.to_ldraw(library), library, library.root)
    assert packed.warnings == []
    assert packed.text.count("0 FILE 77 - 9200.dat") == 1
    assert packed.text.count("0 FILE 3024.dat") == 1

    # Relire ce qu'on a écrit donne le même modèle.
    again = read_model(model.to_ldraw(library), "essai", library).model
    assert [b.model_dump() for b in again.bricks] == [b.model_dump() for b in model.bricks]


def test_shape_drawn_in_the_model_is_one_part(library: LDrawLibrary) -> None:
    # Courroie dessinée à la main avec des primitives, comme dans certains modèles de l'OMR.
    source = _mpd(
        ("main.ldr", f"1 1 0 0 0 {IDENTITY} belt.ldr\n1 4 40 -24 20 {IDENTITY} 3001.dat"),
        ("belt.ldr", _box(4, 4, 4) + _box(8, 2, 2)),
    )
    model = read_model(source, "essai", library).model
    assert [(b.ldraw_id, b.flexible) for b in model.bricks] == [("belt", True), ("3001", False)]
    assert "belt.dat" in model.embedded


def test_missing_part_and_unknown_color_are_reported(library: LDrawLibrary) -> None:
    source = (
        f"1 4 0 0 0 {IDENTITY} 99999.dat\n1 9999 0 0 0 {IDENTITY} 3024.dat\n"
        f"1 0x2FF0000 0 0 0 {IDENTITY} 3024.dat"
    )
    result = read_model(source, "essai", library)
    assert len(result.model.bricks) == 3
    assert result.missing == ["99999"]
    assert any("9999" in w for w in result.warnings)
    assert result.model.bricks[2].color_name == "rouge"


@pytest.mark.parametrize("source", ["", "0 Juste un titre\n", "PK\x03\x04 binaire"])
def test_not_a_model(library: LDrawLibrary, source: str) -> None:
    with pytest.raises(BrickFactoryError):
        read_model(source, "essai", library)


def test_circular_submodels_are_refused(library: LDrawLibrary) -> None:
    source = _mpd(
        ("a.ldr", f"1 16 0 0 0 {IDENTITY} b.ldr"), ("b.ldr", f"1 16 0 0 0 {IDENTITY} a.ldr")
    )
    with pytest.raises(BrickFactoryError, match="boucle"):
        read_model(source, "essai", library)


def test_claude_can_rebuild_an_imported_model(library: LDrawLibrary) -> None:
    """La liste donnée à Claude redonne le même modèle, pièces inclinées comprises."""
    source = "1 14 0 0 0 1 0 0 0 0 -1 0 1 0 3024.dat\n" + f"1 4 0 0 0 {IDENTITY} 3001.dat"
    model = read_model(source, "essai", library).model
    bricks = [
        Brick(
            part=b.ldraw_id,
            color=b.color_code,
            x=b.x,
            y=b.y,
            z=b.z,
            rot=b.rot,
            step=b.step,
            transform=b.transform,
        )
        for b in model.bricks
    ]
    rebuilt = place("essai", bricks, library, library.root)
    assert rebuilt.to_ldraw(library) == model.to_ldraw(library)


def test_old_versions_still_load() -> None:
    old = place("Tour", [Brick(part="3001")]).model_dump()
    for added in ("transform", "flexible"):
        old["bricks"][0].pop(added)
    old.pop("embedded")
    assert BrickModel.model_validate(old).bricks[0].transform is None


def test_string_segments_are_one_piece(library: LDrawLibrary) -> None:
    """LSynth dessine une ficelle maillon par maillon : une seule pièce dans la boîte."""
    links = "\n".join(
        f"0 MLCAD BTG String 1\n1 256 0 {n} 0 {IDENTITY} 77 - LS60.dat" for n in range(50)
    )
    source = _mpd(
        (
            "main.ldr",
            f"1 4 0 0 0 {IDENTITY} 3001.dat\n{links}\n\n{links}\n"
            f"{links.replace('String 1', 'String 2')}\n1 1 0 -24 0 {IDENTITY} 3001.dat",
        ),
        ("77 - LS60.dat", "0 !LDRAW_ORG Unofficial_Part\n" + _box(1, 1, 1)),
    )
    model = read_model(source, "essai", library).model
    assert [b.flexible for b in model.bricks] == [False, True, True, False]
    packed = pack(model.to_ldraw(library), library, library.root)
    assert packed.text.count("77 - ls60.dat\n") + packed.text.count("77 - LS60.dat\n") >= 150
    assert len(read_model(model.to_ldraw(library), "relu", library).model.bricks) == 4
