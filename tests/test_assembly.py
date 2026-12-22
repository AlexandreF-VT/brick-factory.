"""Contrôles de montage : liaisons, chevauchements, pièces flottantes, stabilité."""

import numpy as np
import pytest

from brick_factory import doctor
from brick_factory.checks.assembly import assemble
from brick_factory.checks.report import ModelCheck, check_model
from brick_factory.checks.shapes import CELL, computed_shape, measured_shape
from brick_factory.checks.stability import stability
from brick_factory.parts.catalog import catalog
from brick_factory.parts.placement import resolve_part
from brick_factory.parts.spec import Family
from brick_factory.project.model import Brick, place
from brick_factory.sources.ldraw_geometry import LDrawLibrary

pytest.importorskip("scipy")


def _check(*bricks: Brick) -> ModelCheck:
    return check_model(place("essai", list(bricks)))


def _kinds(check: ModelCheck) -> set[str]:
    return {p.kind for p in check.problems}


def _studs(*bricks: Brick) -> int:
    return sum(link.studs for link in assemble(place("essai", list(bricks))).links)


def test_stacked_bricks_hold() -> None:
    check = _check(Brick(part="brick_2x4"), Brick(part="brick_2x4", z=3, y=2))
    assert (check.status, check.links, check.studs) == ("ok", 1, 4)


@pytest.mark.parametrize("spec", catalog(), ids=lambda s: s.part_id)
def test_every_computed_part_sits_on_a_plate(spec: object) -> None:
    """Chaque pièce posée sur une plaque : prise par ses tenons, sans collision."""
    part = resolve_part(spec.part_id)  # type: ignore[attr-defined]
    family = part.spec.family if part.spec else None
    if family in (Family.TECHNIC_AXLE, Family.TECHNIC_PIN):
        pytest.skip("ne se pose pas sur des tenons")
    for rot in (0, 90, 180, 270):
        width, depth = (part.alignment.studs_x, part.alignment.studs_y)[:: 1 if rot % 180 else -1]
        base = [
            Brick(part="plate_1x1", x=x, y=y)
            for x in range(int(max(width, depth)))
            for y in range(int(max(width, depth)))
        ]
        found = assemble(place("essai", [*base, Brick(part=part.part_id, z=1, rot=rot)]))
        assert not found.collisions
        assert part.spec is not None
        rows = part.spec.studs_y
        if family is Family.SLOPE_INVERTED:
            rows -= part.spec.slope_rows
        elif family is Family.ARCH:
            rows = 2
        assert sum(k.studs for k in found.links) == part.spec.studs_x * rows


def test_half_stud_offset() -> None:
    # Le tenon d'une 1×1 entre dans le tube d'une 2×2 ; à cheval sur une paroi, il bute.
    assert _studs(Brick(part="plate_1x1", x=0.5, y=0.5), Brick(part="brick_2x2", z=1)) == 1
    check = _check(Brick(part="brick_2x4"), Brick(part="brick_2x2", x=0.5, z=3))
    assert "collision" in _kinds(check)


def test_side_stud_and_technic_pin() -> None:
    snot = Brick(part="87087", y=1)
    tilted = (10.0, 10.0, 20.0, 1.0, 0.0, 0.0, 0.0, 0.0, -1.0, 0.0, 1.0, 0.0)
    link = assemble(place("snot", [snot, Brick(part="brick_1x1", z=3, y=1)])).links
    assert [k.studs for k in link] == [1]
    assert assemble(place("snot", [snot, Brick(part="3070b", transform=tilted)])).pieces
    beams = [Brick(part="technic_brick_1x2", x=x) for x in (0, 1)]
    pin = Brick(part="technic_pin", y=0.5, z=1, rot=90)
    found = assemble(place("pin", [*beams, pin]))
    assert not found.collisions
    assert len(found.groups()) == 1


def test_collisions() -> None:
    twice = _check(Brick(part="brick_2x4"), Brick(part="brick_2x4"))
    assert twice.status == "error"
    assert twice.problems[0].pieces == [1, 2]
    assert "collision" in _kinds(_check(Brick(part="3001"), Brick(part="3001", x=1, z=1)))
    side = _check(Brick(part="brick_2x4"), Brick(part="brick_2x4", x=2))
    assert "collision" not in _kinds(side)
    # Sous une pente inversée, la place est libre.
    nested = [Brick(part="slope_inv45_2x1"), Brick(part="slope45_2x1", y=-1, rot=0, z=-3)]
    assert "collision" not in _kinds(_check(*nested))


def test_floating_and_separate_groups() -> None:
    base = Brick(part="brick_2x4")
    floating = _check(base, Brick(part="brick_2x4", z=5))
    assert floating.status == "error"
    assert [p.pieces for p in floating.problems if p.kind == "floating"] == [[2]]
    beside = _check(base, Brick(part="brick_2x4", x=6))
    assert beside.status == "ok"
    assert _kinds(beside) == {"separate"}
    # Une tuile n'a pas de tenon : ce qu'on y pose est posé, pas emboîté.
    assert _kinds(_check(Brick(part="87079"), Brick(part="3001", z=1))) == {"separate"}


def test_one_stud_is_weak() -> None:
    check = _check(Brick(part="brick_2x2"), Brick(part="brick_1x2", x=1, y=1, z=3))
    assert [p.pieces for p in check.problems if p.kind == "weak"] == [[2]]


def test_tipping_over() -> None:
    model = [Brick(part="brick_1x1"), Brick(part="brick_1x8", z=3)]
    assert stability(assemble(place("t", model))).status == "tipping"
    beside = [Brick(part="brick_1x1", y=2), Brick(part="brick_1x8", z=3)]
    assert stability(assemble(place("t", beside))).status == "tipping"
    wide = [Brick(part="brick_1x2", y=3), Brick(part="brick_1x8", z=3)]
    assert stability(assemble(place("t", wide))).status == "stable"


def test_overhang_load_matches_hand_calculation() -> None:
    """Barre 1 × 8 tenue par un bout, sur deux tenons : couple = poids × bras."""
    base = [Brick(part="plate_8x8", y=-6), Brick(part="brick_1x2", z=1)]
    beam = Brick(part="brick_1x8", z=4)
    found = assemble(place("t", [*base, beam]))
    mass = found.pieces[2].shape.mass
    result = stability(found)
    # Centre de la barre à y = 4, appui extrême à y = 1,8. Les deux tenons tirent autant,
    # à y = 0,2 et y = 1,2 : bras de 1,6 et 0,6.
    assert result.load == pytest.approx(mass * (4 - 1.8) / (1.6 + 0.6) / 100, rel=1e-3)
    assert result.status == "stable"


def test_long_heavy_overhang_comes_apart() -> None:
    base = [Brick(part="plate_16x16", y=-14), Brick(part="brick_1x1", y=0, z=1)]
    arm = [Brick(part="brick_2x8", y=7 * i, z=4 + 3 * i) for i in range(5)]
    check = _check(*base, *arm)
    assert check.status == "error"
    assert "overloaded" in _kinds(check)
    assert check.load is not None
    assert check.load > 1


def test_turned_model_gives_same_result() -> None:
    arm = [Brick(part="brick_2x4"), Brick(part="brick_2x8", y=3, z=3)]
    turned = [Brick(part="brick_2x4", rot=90), Brick(part="brick_2x8", x=3, z=3, rot=90)]
    a, b = (stability(assemble(place("t", m))) for m in (arm, turned))
    assert (a.status, round(a.load, 4)) == (b.status, round(b.load, 4))


@pytest.mark.heavy
def test_computed_shapes_match_ldraw() -> None:
    """Nos volumes calculés contre ceux de LDraw : mêmes tenons, même encombrement."""
    root = doctor.ldraw_root()
    if root is None:
        pytest.skip("bibliothèque LDraw absente")
    library = LDrawLibrary(root)
    skipped = {Family.CLIP_PLATE, Family.BAR_PLATE, Family.TECHNIC_AXLE, Family.TECHNIC_PIN}
    for spec in catalog():
        if spec.family in skipped:
            continue
        part = resolve_part(spec.part_id)
        ours, theirs = computed_shape(part, spec), measured_shape(part.ldraw_id, library)
        assert ours is not None
        assert theirs is not None
        assert np.abs(ours.lower - theirs.lower).max() <= 2, spec.part_id
        assert np.abs(ours.upper - theirs.upper).max() <= 2, spec.part_id
        gaps = np.linalg.norm(ours.studs[:, None] - theirs.studs[None], axis=2)
        assert len(ours.studs) == len(theirs.studs), spec.part_id
        assert not gaps.size or gaps.min(axis=1).max() < 0.1, spec.part_id
        points = theirs.origin + (np.argwhere(theirs.solid) + 0.5) * CELL
        assert ours.contains(points).mean() > 0.9, spec.part_id
