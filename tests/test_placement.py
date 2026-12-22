"""Placement : même emprise avec la géométrie LDraw et avec notre pièce de secours."""

from __future__ import annotations

import pytest

from brick_factory import doctor
from brick_factory.errors import NotFoundError
from brick_factory.parts.catalog import catalog
from brick_factory.parts.placement import alignment, ldraw_line, placed_size, resolve_part
from brick_factory.parts.spec import Family
from brick_factory.sources.ldraw_geometry import LDrawLibrary


def _origin(line: str) -> list[float]:
    return [float(v) for v in line.split()[2:5]]


def test_every_catalog_part_resolves_by_id_and_ldraw_number() -> None:
    for spec in catalog():
        assert spec.ldraw_id is not None
        assert resolve_part(spec.part_id).ldraw_id == spec.ldraw_id
        assert resolve_part(spec.ldraw_id).part_id == spec.part_id


@pytest.mark.parametrize("query", ["brick_4x2", "Brick 2×4", "3001.dat", "3001"])
def test_forgiving_names(query: str) -> None:
    assert resolve_part(query).part_id == "brick_2x4"


def test_unknown_part_suggests() -> None:
    with pytest.raises(NotFoundError, match="brick_2x"):
        resolve_part("brick_2x5")


def test_brick_corner_at_origin() -> None:
    # 2×4 : 2 tenons selon X, 4 selon Y ; dessus du corps à 24 LDU.
    line = ldraw_line(resolve_part("3001"), 4, 0, 0, 0)
    assert _origin(line) == [20, -24, 40]
    turned = ldraw_line(resolve_part("3001"), 4, 0, 0, 3, rot=90)
    assert _origin(turned) == [40, -48, 20]
    assert placed_size(alignment(resolve_part("3001").spec), 90) == (4, 2)  # type: ignore[arg-type]


def _bounds(line: str, library: LDrawLibrary) -> tuple[list[float], list[float]]:
    """Encombrement dans le repère du modèle (tenons, tenons, plaques)."""
    import numpy as np

    fields = line.split()
    v = [float(n) for n in fields[2:14]]
    points = library.triangles(fields[14]).reshape(-1, 3)
    placed = points @ np.array(v[3:]).reshape(3, 3).T + np.array(v[:3])
    model = np.column_stack([placed[:, 0] / 20, placed[:, 2] / 20, -placed[:, 1] / 8])
    return model.min(axis=0).tolist(), model.max(axis=0).tolist()


@pytest.mark.heavy
@pytest.mark.parametrize("rot", [0, 90, 180, 270])
def test_footprint_with_fallback_geometry(rot: int, tmp_path) -> None:  # type: ignore[no-untyped-def]
    pytest.importorskip("cadquery")
    from brick_factory.sources.ldraw_pack import parametric_dat

    (tmp_path / "parts").mkdir()
    wanted = ("3001", "3039", "3665", "15068", "3659", "3705", "3673", "2431")
    for ldraw_id in wanted:
        (tmp_path / "parts" / f"{ldraw_id}.dat").write_text(parametric_dat(ldraw_id))
    library = LDrawLibrary(tmp_path)
    for ldraw_id in wanted:
        _check(ldraw_id, rot, library)


@pytest.mark.heavy
def test_all_catalog_footprints_with_ldraw_library() -> None:
    pytest.importorskip("numpy")
    root = doctor.ldraw_root()
    if root is None:
        pytest.skip("bibliothèque LDraw absente")
    library = LDrawLibrary(root)
    for spec in catalog():
        assert spec.ldraw_id is not None
        for rot in (0, 90, 180, 270):
            _check(spec.ldraw_id, rot, library)


def _check(ldraw_id: str, rot: int, library: LDrawLibrary) -> None:
    part = resolve_part(ldraw_id)
    assert part.spec is not None
    x, y, z = 3, -2, 6
    lo, hi = _bounds(ldraw_line(part, 4, x, y, z, rot), library)
    width, depth = placed_size(part.alignment, rot)
    if part.spec.family in (Family.TECHNIC_AXLE, Family.TECHNIC_PIN):
        # Plus étroits qu'un tenon : centrés, et couchés à hauteur des trous.
        assert (lo[0] + hi[0]) / 2 == pytest.approx(x + width / 2, abs=0.03)
        assert (lo[1] + hi[1]) / 2 == pytest.approx(y + depth / 2, abs=0.03)
        assert (lo[2] + hi[2]) / 2 == pytest.approx(z + 0.75, abs=0.03)
        assert max(hi[0] - lo[0], hi[1] - lo[1]) == pytest.approx(max(width, depth), abs=0.06)
        return
    assert lo[2] == pytest.approx(z, abs=0.03), ldraw_id
    # Tenon latéral, clip et poignée dépassent d'un seul côté, d'un tenon au plus.
    extra = 0.85 if part.spec.family in _PROTRUDING else 0.03
    sides = [x - lo[0], y - lo[1], hi[0] - x - width, hi[1] - y - depth]
    assert all(-0.03 <= side <= extra for side in sides), (ldraw_id, rot, sides)
    assert sum(side > 0.03 for side in sides) == (1 if extra > 0.1 else 0), (ldraw_id, rot, sides)


_PROTRUDING = (Family.SNOT_BRICK, Family.CLIP_PLATE, Family.BAR_PLATE)
