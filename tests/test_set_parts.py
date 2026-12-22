"""Planche de pièces d'un set sans modèle 3D."""

from pathlib import Path

import pytest

from brick_factory.errors import NotFoundError
from brick_factory.sources.inventory import InventoryRow
from brick_factory.sources.ldraw_geometry import LDrawLibrary
from brick_factory.sources.set_parts import lay_out

COLORS = {4: 4, 7: 71}


@pytest.fixture
def library(tmp_path: Path) -> LDrawLibrary:
    for sub in ("parts", "p"):
        (tmp_path / sub).mkdir()
    for name in ("3001", "3626b", "973", "3818", "3819", "3820", "8000a"):
        (tmp_path / f"parts/{name}.dat").write_text(
            f"0 Pièce {name}\n0 !LDRAW_ORG Part\n"
            "4 16 -40 0 -20 40 0 -20 40 0 20 -40 0 20\n"
            "4 16 -40 24 -20 40 24 -20 40 24 20 -40 24 20\n"
        )
    return LDrawLibrary(tmp_path)


def _row(part: str, color: int, quantity: int = 1, name: str = "x") -> InventoryRow:
    return InventoryRow(part, color, quantity, name, str(color))


def test_one_color_per_step_without_overlap(library: LDrawLibrary) -> None:
    rows = [_row("3001", 7, 2), _row("3001", 4, 5), _row("s1", 4, 1, "Sticker Sheet")]
    model = lay_out("essai", rows, library, COLORS).model
    assert [(b.color_code, b.step) for b in model.bricks] == [(4, 1)] * 5 + [(71, 2)] * 2
    places = [(b.x, b.y, b.x + b.size[0], b.y + b.size[1]) for b in model.bricks]
    for i, a in enumerate(places):
        for b in places[:i]:
            assert a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]
    assert {b.z for b in model.bricks} == {0}
    assert all(b.transform is None for b in model.bricks)  # pièces modifiables par Claude


def test_closest_ldraw_part(library: LDrawLibrary) -> None:
    def parts(number: str, **options: dict[str, set[str]]) -> list[str]:
        found = lay_out("x", [_row(number, 4)], library, COLORS, **options).model.bricks
        return sorted(b.ldraw_id for b in found)

    assert parts("3626bpr0001") == ["3626b"]  # sans décor
    assert parts("3626cpr0001") == ["3626b"]  # autre variante de moule
    assert parts("8000") == ["8000a"]
    assert parts("973pr1c01h02") == ["3818", "3819", "3820", "3820", "973"]
    assert parts("555", alternates={"555": {"3001"}}) == ["3001"]


def test_absent_parts_are_reported(library: LDrawLibrary) -> None:
    rows = [_row("3001", 4), _row("777", 4, 3), _row("3001c01", 4)]
    result = lay_out("essai", rows, library, COLORS)
    assert len(result.model.bricks) == 1
    assert any(w.startswith("4 pièce(s)") for w in result.warnings)
    with pytest.raises(NotFoundError):
        lay_out("essai", [_row("777", 4)], library, COLORS)
