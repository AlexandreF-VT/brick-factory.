"""Comparaison d'un modèle LDraw avec l'inventaire officiel d'un set."""

from pathlib import Path

import pytest

from brick_factory.project.model import BrickModel, PlacedBrick
from brick_factory.sources.inventory import InventoryRow, compare
from brick_factory.sources.ldraw_geometry import LDrawLibrary

COLORS = {0: 0, 4: 4, 7: 7, 14: 14}


@pytest.fixture
def library(tmp_path: Path) -> LDrawLibrary:
    (tmp_path / "parts").mkdir()
    (tmp_path / "parts/122c01.dat").write_text(
        "0 Plaque avec roues\n0 !LDRAW_ORG Shortcut\n"
        "1 16 0 0 0 1 0 0 0 1 0 0 0 1 122.dat\n"
        "1 4 0 0 0 1 0 0 0 1 0 0 0 1 8.dat\n1 4 9 0 0 1 0 0 0 1 0 0 0 1 8.dat\n"
    )
    (tmp_path / "parts/4592c01.dat").write_text(
        "0 ~Levier complet (Obsolete)\n0 !LDRAW_ORG Shortcut\n"
        "1 16 0 0 0 1 0 0 0 1 0 0 0 1 4592.dat\n1 0 0 0 0 1 0 0 0 1 0 0 0 1 4593.dat\n"
    )
    (tmp_path / "parts/9400.dat").write_text(
        "0 =Assiette\n0 !LDRAW_ORG Part Alias\n1 16 0 0 0 1 0 0 0 1 0 0 0 1 9410.dat\n"
    )
    (tmp_path / "parts/9410.dat").write_text("0 Assiette\n0 !LDRAW_ORG Part\n")
    return LDrawLibrary(tmp_path)


def _model(*parts: tuple[str, int], flexible: str = "") -> BrickModel:
    return BrickModel(
        title="x",
        bricks=[
            PlacedBrick(
                part=p, ldraw_id=p, name=f"Pièce {p}", color_code=c, color_name=str(c),
                color_value="#000000", x=0, y=0, z=0, rot=0, size=(1, 1), step=1,
                flexible=p == flexible,
            )
            for p, c in parts
        ],
    )  # fmt: skip


def _row(part: str, color: int, quantity: int = 1, name: str = "") -> InventoryRow:
    return InventoryRow(part, color, quantity, name or f"Part {part}", str(color))


def test_exact(library: LDrawLibrary) -> None:
    check = compare(
        [_row("3001", 4, 2), _row("3024", 7)],
        _model(("3001", 4), ("3024", 7), ("3001", 4)),
        library,
        COLORS,
    )
    assert (check.status, check.official, check.model, check.matched) == ("exact", 3, 3, 3)
    assert not (check.missing or check.extra or check.equivalents)


def test_missing_and_extra(library: LDrawLibrary) -> None:
    check = compare(
        [_row("3001", 4, 2), _row("3003", 0)], _model(("3001", 4), ("3024", 7)), library, COLORS
    )
    assert check.status == "different"
    assert [(d.part, d.count) for d in check.missing] == [("3001", 1), ("3003", 1)]
    assert [(d.part, d.count) for d in check.extra] == [("3024", 1)]


def test_wrong_color_is_not_a_match(library: LDrawLibrary) -> None:
    check = compare([_row("3001", 4)], _model(("3001", 14)), library, COLORS)
    assert (check.status, check.matched) == ("different", 0)
    assert [(c.official, c.model, c.count) for c in check.colors] == [("3001, 4", "3001, 14", 1)]
    assert not check.missing and not check.extra


@pytest.mark.parametrize(
    ("official", "ldraw", "reason"),
    [
        ("3794b", "3794a", "variante de moule"),
        ("3626cpr0001", "3626bps3", "décor différent"),
        ("3626b", "3626bp01", "décor différent"),
        ("9301", "9300", "variante de moule"),
    ],
)
def test_equivalents_are_listed(
    library: LDrawLibrary, official: str, ldraw: str, reason: str
) -> None:
    check = compare([_row(official, 14)], _model((ldraw, 14)), library, COLORS, {"9301": {"9300"}})
    assert (check.status, check.matched) == ("equivalent", 1)
    assert [(e.official, e.model, e.reason) for e in check.equivalents] == [
        (official, ldraw, reason)
    ]


def test_different_assemblies_are_not_equivalent(library: LDrawLibrary) -> None:
    check = compare([_row("4592c02", 0)], _model(("4592c05", 0)), library, COLORS)
    assert check.matched == 0


def test_exact_match_wins_over_a_variant(library: LDrawLibrary) -> None:
    check = compare(
        [_row("3794a", 7), _row("3794b", 7)], _model(("3794b", 7), ("3794a", 7)), library, COLORS
    )
    assert check.status == "exact"


def test_minifig_torso_and_legs_are_assembled(library: LDrawLibrary) -> None:
    check = compare(
        [_row("973pr0001c01", 4, 2), _row("970c00", 0, 2)],
        _model(
            *[("973ps1", 4), ("3818", 4), ("3819", 4), ("3820", 14), ("3820", 14)] * 2,
            *[("3815", 0), ("3816", 0), ("3817", 0)] * 2,
        ),
        library,
        COLORS,
    )
    assert (check.status, check.official, check.matched) == ("equivalent", 4, 4)
    assert not check.extra


def test_ldraw_shortcut_against_loose_parts_and_back(library: LDrawLibrary) -> None:
    loose = [_row("122", 7), _row("8", 4, 2)]
    check = compare(loose, _model(("122c01", 7)), library, COLORS)
    assert (check.matched, check.extra, check.missing) == (3, [], [])
    parts = _model(("122", 7), ("8", 4), ("8", 4))
    check = compare([_row("122c01", 7)], parts, library, COLORS)
    assert (check.matched, check.extra, check.missing) == (1, [], [])


def test_flexible_and_stickers(library: LDrawLibrary) -> None:
    check = compare(
        [_row("73590c02a", 0, name="Hose Flexible 8.5L"), _row("s1", 9999, name="Sticker Sheet")],
        _model(("77 - tuyau", 0), flexible="77 - tuyau"),
        library,
        COLORS,
    )
    assert (check.status, check.official, check.matched) == ("equivalent", 1, 1)
    assert check.stickers == 1


def test_embedded_part_keeps_its_number(library: LDrawLibrary) -> None:
    check = compare([_row("30658", 0)], _model(("10174 - 30658", 0)), library, COLORS)
    assert check.status == "exact"


@pytest.mark.parametrize(("official", "ldraw"), [("9400", "9410"), ("9410", "9400")])
def test_two_numbers_of_the_same_part(library: LDrawLibrary, official: str, ldraw: str) -> None:
    check = compare([_row(official, 7)], _model((ldraw, 7)), library, COLORS)
    assert [(e.official, e.model, e.reason) for e in check.equivalents] == [
        (official, ldraw, "autre numéro")
    ]


def test_lever_in_one_or_two_pieces(library: LDrawLibrary) -> None:
    levers = [_row("298c02", 7, 2)]
    loose = _model(*[("4592", 7), ("4593", 0)] * 2)
    complete = _model(*[("4592c01", 7)] * 2)
    for model in (loose, complete):
        check = compare(levers, model, library, COLORS)
        assert (check.status, check.matched, check.extra) == ("equivalent", 2, [])
    check = compare(levers, _model(("4592", 4), ("4593", 0)), library, COLORS)
    assert check.matched == 0


def test_hose_drawn_segment_by_segment(library: LDrawLibrary) -> None:
    segments = [("750", 7), *[("755", 7)] * 2, *[("756", 7)] * 20, ("750", 7)]
    check = compare(
        [_row("73590c02a", 7, name="Hose Flexible 8.5L")], _model(*segments), library, COLORS
    )
    assert (check.status, check.matched, check.extra) == ("equivalent", 1, [])


def test_old_and_new_greys_are_paired_first(library: LDrawLibrary) -> None:
    # Gris « bleuté » (71) posé en ancien gris (7) ; l'autre écart est une vraie erreur.
    colors = {7: 7, 36: 36, 71: 71}
    check = compare(
        [_row("6141", 47), _row("6141", 71)], _model(("6141", 7), ("6141", 36)), library, colors
    )
    assert [(c.official, c.model) for c in check.colors] == [
        ("6141, 47", "6141, 36"),
        ("6141, 71", "6141, 7"),
    ]
