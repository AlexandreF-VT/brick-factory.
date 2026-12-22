"""Construction CadQuery des pièces (extra ``cad``)."""

from pathlib import Path

import pytest

from brick_factory.checks.mesh import check_mesh
from brick_factory.geometry.fabrication import NOMINAL_FAB, FabricationParams
from brick_factory.parts.catalog import catalog
from brick_factory.parts.nominal import NOMINAL
from brick_factory.parts.spec import Family, PartSpec

pytestmark = pytest.mark.heavy
pytest.importorskip("cadquery")

from brick_factory.parts import cad  # noqa: E402
from brick_factory.parts.mesh import export_3mf, to_mesh  # noqa: E402


def _one_per_family() -> list[PartSpec]:
    seen: dict[Family, PartSpec] = {}
    for spec in catalog():
        if spec.family not in seen and spec.studs_x * spec.studs_y <= 8:
            seen[spec.family] = spec
    return list(seen.values())


@pytest.mark.parametrize("spec", _one_per_family(), ids=lambda s: s.part_id)
def test_every_family_builds_watertight(spec: PartSpec) -> None:
    report = check_mesh(to_mesh(cad.build(spec)))
    assert report.ok, report.problems


@pytest.mark.parametrize(("nx", "ny", "plates"), [(2, 4, 3), (1, 3, 3), (2, 2, 1), (1, 1, 1)])
def test_box_part_extents(nx: int, ny: int, plates: int) -> None:
    spec = PartSpec(Family.BRICK if plates == 3 else Family.PLATE, nx, ny, plates=plates)
    width, length = NOMINAL.outer_size(nx, ny)
    expected = (width, length, NOMINAL.height(plates) + NOMINAL.stud_height)
    report = check_mesh(to_mesh(cad.build(spec)), expected_extents=expected)
    assert report.ok, report.problems


def test_stud_offset_adds_material() -> None:
    spec = PartSpec(Family.PLATE, 2, 2, plates=1, open_bottom=False)
    base = to_mesh(cad.build(spec)).volume
    bigger = to_mesh(cad.build(spec, NOMINAL_FAB.with_offsets(stud=0.1))).volume
    # 4 tenons, Ø 4,8 → 4,9, hauteur 1,7 : ≈ 2,6 mm³ de plus.
    expected = 4 * 3.14159 / 4 * (4.9**2 - 4.8**2) * NOMINAL.stud_height
    assert bigger - base == pytest.approx(expected, rel=0.05)


def test_tube_offset_changes_tube() -> None:
    spec = PartSpec(Family.BRICK, 2, 2, studs=False)
    base = to_mesh(cad.build(spec)).volume
    tighter = to_mesh(cad.build(spec, NOMINAL_FAB.with_offsets(tube=0.1))).volume
    assert tighter > base


def test_shrink_compensation_scales_mesh() -> None:
    fab = FabricationParams(xy_shrink_percent=1.0)
    mesh = to_mesh(cad.build(PartSpec(Family.TILE, 2, 4, plates=1, studs=False), fab), fab)
    width, length = NOMINAL.outer_size(2, 4)
    assert mesh.extents[0] == pytest.approx(width / 0.99, abs=1e-3)
    assert mesh.extents[1] == pytest.approx(length / 0.99, abs=1e-3)
    assert mesh.extents[2] == pytest.approx(NOMINAL.plate_height, abs=1e-3)


def test_chamfers_keep_extents() -> None:
    fab = FabricationParams(stud_chamfer=0.2, elephant_foot=0.2)
    spec = PartSpec(Family.BRICK, 2, 2)
    width, length = NOMINAL.outer_size(2, 2)
    expected = (width, length, NOMINAL.brick_height + NOMINAL.stud_height)
    assert check_mesh(to_mesh(cad.build(spec, fab), fab), expected).ok


def test_technic_brick_has_holes() -> None:
    plain = to_mesh(cad.build(PartSpec(Family.BRICK, 1, 4))).volume
    technic = to_mesh(cad.build(PartSpec(Family.TECHNIC_BRICK, 1, 4))).volume
    assert technic != pytest.approx(plain, rel=0.01)


def test_export_3mf(tmp_path: Path) -> None:
    import zipfile

    mesh = to_mesh(cad.build(PartSpec(Family.PLATE, 1, 1, plates=1)))
    path = export_3mf([("a", mesh), ("b", mesh)], tmp_path / "x.3mf")
    with zipfile.ZipFile(path) as archive:
        model = archive.read("3D/3dmodel.model").decode()
        assert "[Content_Types].xml" in archive.namelist()
    assert model.count("<object ") == 2
    assert 'name="b"' in model


def test_axle_is_short_round_and_bevelled() -> None:
    """Un axe de 3 fait 23,6 mm, tourne dans un trou rond de 4,8 et a des bouts biseautés."""
    spec = PartSpec(Family.TECHNIC_AXLE, 1, 3)
    mesh = to_mesh(cad.build(spec, NOMINAL_FAB), NOMINAL_FAB)
    width, length, height = (float(e) for e in mesh.extents)
    assert (width, length, height) == pytest.approx((4.8, 23.6, 4.8), abs=0.01)
    radii = ((mesh.vertices[:, [0, 2]] - (0, NOMINAL.axle_cross_width / 2)) ** 2).sum(axis=1) ** 0.5
    assert radii.max() <= NOMINAL.axle_cross_width / 2 + 0.005
    ends = abs(mesh.vertices[:, 1]) > length / 2 - 0.01
    assert radii[ends].max() == pytest.approx(2.1, abs=0.01)
