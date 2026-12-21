"""Conversion LDraw → maillage avec connecteurs calibrés (extra ``cad``)."""

from pathlib import Path

import pytest

from brick_factory.geometry.fabrication import NOMINAL_FAB, FabricationParams
from brick_factory.parts.nominal import NOMINAL
from brick_factory.sources.ldraw_geometry import LDrawLibrary

pytestmark = pytest.mark.heavy
pytest.importorskip("trimesh")
pytest.importorskip("manifold3d")

from brick_factory.sources.ldraw_convert import convert  # noqa: E402

CUBE = """0 cube unité fermé
4 16 -1 -1 -1 -1 -1 1 1 -1 1 1 -1 -1
4 16 -1 1 -1 1 1 -1 1 1 1 -1 1 1
4 16 -1 -1 -1 1 -1 -1 1 1 -1 -1 1 -1
4 16 -1 -1 1 -1 1 1 1 1 1 1 -1 1
4 16 -1 -1 -1 -1 1 -1 -1 1 1 -1 -1 1
4 16 1 -1 -1 1 -1 1 1 1 1 1 1 -1
"""


@pytest.fixture
def library(tmp_path: Path) -> LDrawLibrary:
    """Brique 1×1 pleine (20 × 24 × 20 LDU) avec un tenon ``stud.dat``."""
    (tmp_path / "parts").mkdir()
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "cube.dat").write_text(CUBE, encoding="utf-8")
    # Le vrai stud.dat va de Y = 0 à Y = −4 (vers le haut) ; un triangle suffit ici.
    (tmp_path / "p" / "stud.dat").write_text("0 Stud\n3 16 6 0 0 -6 0 0 0 -4 0\n", encoding="utf-8")
    (tmp_path / "parts" / "9002.dat").write_text(
        "0 Brick  1 x  1 test\n"
        "1 16 0 12 0 10 0 0 0 12 0 0 0 10 cube.dat\n"
        "1 16 0 0 0 1 0 0 0 1 0 0 0 1 stud.dat\n",
        encoding="utf-8",
    )
    return LDrawLibrary(tmp_path)


def test_stud_is_replaced_and_gap_applied(library: LDrawLibrary) -> None:
    result = convert(library, "9002")
    assert result.connectors == {"stud": 1}
    assert result.watertight
    width = 8.0 - 2 * NOMINAL.gap_per_side
    x, y, z = result.mesh.extents
    assert x == pytest.approx(width, abs=1e-3)
    assert y == pytest.approx(width, abs=1e-3)
    assert z == pytest.approx(NOMINAL.brick_height + NOMINAL.stud_height, abs=1e-3)
    assert library.title("9002") == "Brick 1 x 1 test"


def test_stud_offset_and_shrink(library: LDrawLibrary) -> None:
    base = convert(library, "9002").mesh.volume
    bigger = convert(library, "9002", NOMINAL_FAB.with_offsets(stud=0.2)).mesh.volume
    assert bigger > base
    fab = FabricationParams(xy_shrink_percent=1.0)
    scaled = convert(library, "9002", fab).mesh
    assert scaled.extents[0] == pytest.approx(7.8 / 0.99, abs=1e-3)


def test_build_part_falls_back_to_ldraw(library: LDrawLibrary) -> None:
    pytest.importorskip("cadquery")
    from brick_factory.parts.builder import PartNotFoundError, build_part

    built = build_part("9002", NOMINAL_FAB, library)
    assert built.method == "ldraw"
    assert built.part_id == "ldraw_9002"
    assert build_part("brick_1x1", NOMINAL_FAB, library).method == "parametric"
    with pytest.raises(PartNotFoundError):
        build_part("9002", NOMINAL_FAB, None)
    with pytest.raises(PartNotFoundError):
        build_part("12345", NOMINAL_FAB, library)
