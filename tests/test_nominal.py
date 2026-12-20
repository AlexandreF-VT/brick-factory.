import pytest

from brick_factory.parts.nominal import LDU_MM, NOMINAL, ldu_to_mm, mm_to_ldu


def test_brick_2x4_outer_size() -> None:
    assert NOMINAL.outer_size(2, 4) == (15.8, 31.8)


def test_three_plates_make_a_brick() -> None:
    assert NOMINAL.height(3) == NOMINAL.brick_height
    assert NOMINAL.height(1) == NOMINAL.plate_height


@pytest.mark.parametrize(("studs_x", "studs_y"), [(0, 1), (1, 0), (-1, 2)])
def test_outer_size_rejects_empty(studs_x: int, studs_y: int) -> None:
    with pytest.raises(ValueError):
        NOMINAL.outer_size(studs_x, studs_y)


def test_height_rejects_zero() -> None:
    with pytest.raises(ValueError):
        NOMINAL.height(0)


def test_tube_grips_studs() -> None:
    # Le tube inférieur touche presque les quatre tenons : jeu ≈ 0 (serrage).
    assert abs(NOMINAL.tube_wall_contact_gap) < 0.01


def test_ldraw_units() -> None:
    assert LDU_MM == 0.4
    assert mm_to_ldu(NOMINAL.pitch) == pytest.approx(20)
    assert mm_to_ldu(NOMINAL.brick_height) == pytest.approx(24)
    assert ldu_to_mm(8) == pytest.approx(NOMINAL.plate_height)


def test_nominal_is_immutable() -> None:
    with pytest.raises(AttributeError):
        NOMINAL.pitch = 7.9  # type: ignore[misc]
