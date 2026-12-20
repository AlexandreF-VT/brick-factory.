"""Vérifie que les bibliothèques reprises (extras cad et ldraw) s'installent et marchent.

Ignorés si les extras ne sont pas installés (job CI « léger »).
"""

from pathlib import Path

import pytest

from brick_factory.parts.nominal import NOMINAL

pytestmark = pytest.mark.heavy


def test_cadquery_brick_body_to_stl(tmp_path: Path) -> None:
    cq = pytest.importorskip("cadquery")
    trimesh = pytest.importorskip("trimesh")
    width, length = NOMINAL.outer_size(2, 4)
    body = cq.Workplane("XY").box(width, length, NOMINAL.brick_height)
    stl = tmp_path / "body.stl"
    cq.exporters.export(body, str(stl))
    mesh = trimesh.load(stl)
    assert mesh.is_watertight
    assert mesh.volume == pytest.approx(width * length * NOMINAL.brick_height, rel=1e-3)


def test_manifold_boolean() -> None:
    manifold3d = pytest.importorskip("manifold3d")
    cube = manifold3d.Manifold.cube((8.0, 8.0, 9.6))
    hole = manifold3d.Manifold.cylinder(9.6, 2.4, 2.4, 64).translate((4.0, 4.0, 0.0))
    assert (cube - hole).volume() < cube.volume()


def test_ldraw_libraries_import() -> None:
    pytest.importorskip("ldraw")
    rebrickable = pytest.importorskip("rebrickable")
    assert rebrickable is not None
