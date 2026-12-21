import pytest

from brick_factory.parts.catalog import catalog, get
from brick_factory.parts.spec import Family, PartSpec


def test_catalog_size_and_unique_ids() -> None:
    specs = catalog()
    assert len(specs) >= 100
    ids = [s.part_id for s in specs]
    assert len(ids) == len(set(ids))
    ldraw = [s.ldraw_id for s in specs if s.ldraw_id]
    assert len(ldraw) == len(set(ldraw))


def test_every_family_is_present() -> None:
    assert {s.family for s in catalog()} == set(Family)


def test_get_by_id_or_ldraw() -> None:
    assert get("brick_2x4").ldraw_id == "3001"
    assert get("3001.dat").part_id == "brick_2x4"
    assert get("3039").part_id == "slope45_2x2"
    with pytest.raises(KeyError):
        get("9999999")


def test_part_ids() -> None:
    assert PartSpec(Family.PLATE, 1, 2, plates=1).part_id == "plate_1x2"
    assert PartSpec(Family.BRICK, 1, 2, plates=6).part_id == "brick_1x2x6p"
    assert PartSpec(Family.SLOPE, 4, 3, slope_rows=2).part_id == "slope33_3x4"
    assert PartSpec(Family.TECHNIC_AXLE, 1, 6).part_id == "technic_axle_6"
    assert PartSpec(Family.ARCH, 1, 6, plates=6).part_id == "arch_1x6x6p"
    assert PartSpec(Family.CURVED_SLOPE, 1, 2, plates=2).part_id == "curved_slope_2x1"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"family": Family.BRICK, "studs_x": 0},
        {"family": Family.BRICK, "plates": 0},
        {"family": Family.SLOPE, "studs_y": 2, "slope_rows": 2},
        {"family": Family.ARCH, "studs_x": 2, "studs_y": 4},
    ],
)
def test_invalid_specs(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        PartSpec(**kwargs)  # type: ignore[arg-type]
