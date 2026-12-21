import csv
import json
import zipfile
from pathlib import Path

import pytest

from brick_factory.calibration.coupons import (
    GridSettings,
    Orientation,
    coupons_for,
    m1_coupons,
    offset_grid,
)


def test_offset_grid_matches_plan() -> None:
    # Plan v3, section 11.3 : −0,10 à +0,10 mm, pas 0,025.
    assert offset_grid() == [-0.1, -0.075, -0.05, -0.025, 0.0, 0.025, 0.05, 0.075, 0.1]
    assert offset_grid(0.05, 0.01, 3) == [0.04, 0.05, 0.06]


def test_m1_has_two_orientations() -> None:
    coupons = m1_coupons()
    assert len(coupons) == 60
    assert {c.orientation for c in coupons} == set(Orientation)
    codes = [c.code for c in coupons]
    assert len(codes) == len(set(codes))
    assert {c.variable for c in coupons} == {"stud", "tube", "pin", "rib"}


@pytest.mark.parametrize(("model", "count"), [("M2", 32), ("M3", 19)])
def test_model_sizes(model: str, count: int) -> None:
    coupons = coupons_for(model)
    assert len(coupons) == count
    assert len({c.code for c in coupons}) == count


def test_fine_grid() -> None:
    grid = GridSettings(step=0.01, count=5, centers={"stud": 0.05})
    studs = [c for c in m1_coupons(grid, (Orientation.UP,)) if c.variable == "stud"]
    assert [c.offset for c in studs] == [0.03, 0.04, 0.05, 0.06, 0.07]


def test_coupon_applies_only_its_offset() -> None:
    from brick_factory.geometry.fabrication import FabricationParams, Offsets

    base = FabricationParams(offsets=Offsets(tube=-0.02))
    coupon = next(c for c in m1_coupons() if c.code == "S1")
    fab = coupon.fabrication(base)
    assert fab.offsets.stud == -0.1
    assert fab.offsets.tube == -0.02


def test_unknown_model() -> None:
    with pytest.raises(ValueError):
        coupons_for("M9")


@pytest.mark.heavy
def test_generate_m2(tmp_path: Path) -> None:
    pytest.importorskip("cadquery")
    from brick_factory.calibration.plates import BED_MM, generate
    from brick_factory.geometry.fabrication import FabricationParams

    result = generate("m2", tmp_path, FabricationParams(xy_shrink_percent=0.65))
    assert result.summary()["ok"], result.problems
    folder = tmp_path / "M2"
    assert len(list((folder / "stl").glob("*.stl"))) == 32
    assert [p.name for p in result.plates] == ["M2-tenons-haut-plateau1.3mf"]
    manifest = json.loads((folder / "manifeste.json").read_text(encoding="utf-8"))
    assert manifest["coupons"][0]["code"] == "H1"
    with (folder / "fiche_mesures.csv").open(encoding="utf-8") as handle:
        rows = list(csv.reader(handle, delimiter=";"))
    assert len(rows) == 33
    assert "LISEZMOI.md" in {p.name for p in folder.iterdir()}
    # Tous les objets tiennent dans le plateau.
    with zipfile.ZipFile(result.plates[0]) as archive:
        model = archive.read("3D/3dmodel.model").decode()
    assert model.count("<object ") == 32
    import re

    xs = [float(v) for v in re.findall(r' x="([-\d.]+)"', model)]
    ys = [float(v) for v in re.findall(r' y="([-\d.]+)"', model)]
    assert min(xs) >= 0 and max(xs) <= BED_MM[0]
    assert min(ys) >= 0 and max(ys) <= BED_MM[1]


@pytest.mark.heavy
def test_pack_spreads_over_plates() -> None:
    trimesh = pytest.importorskip("trimesh")
    from brick_factory.calibration.plates import pack

    coupon = m1_coupons()[0]
    box = trimesh.creation.box((100.0, 100.0, 5.0))
    # 232 mm utiles : 2 × 2 pavés de 100 mm par plateau.
    placements = pack([(coupon, box)] * 5)
    assert [p.plate for p in placements] == [1, 1, 1, 1, 2]
