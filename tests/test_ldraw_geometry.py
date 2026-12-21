from pathlib import Path

import pytest

from brick_factory import doctor
from brick_factory.sources.ldraw_geometry import (
    LDrawFileNotFoundError,
    LDrawLibrary,
    compare_extents,
    part_extents,
)


@pytest.fixture
def library(tmp_path: Path) -> LDrawLibrary:
    """Mini-bibliothèque : une « brique » 1×1 faite d'un cube primitif mis à l'échelle."""
    (tmp_path / "parts" / "s").mkdir(parents=True)
    (tmp_path / "p").mkdir()
    # Cube unité centré, en quadrilatères (dessus et dessous) + triangles.
    (tmp_path / "p" / "box.dat").write_text(
        "0 cube\n4 16 -1 -1 -1 1 -1 -1 1 -1 1 -1 -1 1\n4 16 -1 1 -1 1 1 -1 1 1 1 -1 1 1\n",
        encoding="utf-8",
    )
    # Brique 1×1 : 20 × 24 × 20 LDU, origine en haut (Y vers le bas).
    (tmp_path / "parts" / "s" / "body.dat").write_text(
        "1 16 0 12 0 10 0 0 0 12 0 0 0 10 box.dat\n", encoding="utf-8"
    )
    (tmp_path / "parts" / "9001.dat").write_text(
        "0 Brique test\n1 16 0 0 0 1 0 0 0 1 0 0 0 1 s\\body.dat\n"
        "1 16 0 0 0 1 0 0 0 1 0 0 0 1 absent.dat\n",
        encoding="utf-8",
    )
    return LDrawLibrary(tmp_path)


def test_extents_in_mm(library: LDrawLibrary) -> None:
    assert part_extents(library, "9001") == (8.0, 8.0, 9.6)


def test_missing_file(library: LDrawLibrary) -> None:
    with pytest.raises(LDrawFileNotFoundError):
        library.find("nope.dat")


def test_compare_adds_gap_and_ignores_orientation() -> None:
    ok = compare_extents("brick_2x4", "3001", (15.8, 31.8, 11.3), (32.0, 16.0, 11.2))
    assert ok.ok
    assert ok.deltas_mm == (0.0, 0.0, 0.1)
    bad = compare_extents("brick_2x4", "3002", (15.8, 31.8, 11.3), (24.0, 16.0, 11.2))
    assert not bad.ok


def test_compare_any_orientation() -> None:
    result = compare_extents(
        "axle", "4519", (4.8, 24.0, 4.8), (24.0, 4.8, 4.8), any_orientation=True
    )
    assert result.ok


@pytest.mark.heavy
def test_catalog_matches_real_ldraw() -> None:
    """Avec la vraie bibliothèque LDraw (Mac, après bf setup ldraw) : un échantillon."""
    pytest.importorskip("cadquery")
    root = doctor.ldraw_root()
    if root is None:
        pytest.skip("bibliothèque LDraw absente")
    from brick_factory.parts.catalog import get
    from brick_factory.parts.verify import verify_parts

    sample = [get(i) for i in ("3001", "3024", "3039", "3701", "3062b", "4519")]
    results = verify_parts(sample, LDrawLibrary(root))
    assert all(r.ok for r in results), [r.as_dict() for r in results if not r.ok]
