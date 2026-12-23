"""Retouches de forme et création directe à partir de volumes."""

import numpy as np
import pytest

from brick_factory.engine.adjust import adjust, drop_dust, straighten
from brick_factory.engine.form import build_form
from brick_factory.engine.generate import Options, generate
from brick_factory.engine.samples import sample
from brick_factory.engine.sketch import Volume, build
from brick_factory.errors import BrickFactoryError
from brick_factory.parts.colors import resolve_color

pytest.importorskip("scipy")
trimesh = pytest.importorskip("trimesh")


def _box(size: tuple[float, float, float], at: tuple[float, float, float] = (0, 0, 0)):  # type: ignore[no-untyped-def]
    mesh = trimesh.creation.box(size)
    mesh.apply_translation(at)
    return mesh


def test_straighten() -> None:
    turned, _ = adjust([_box((10, 4, 3))], turn=20)
    assert straighten(turned) == pytest.approx(-20, abs=0.5)
    back, angle = adjust(turned, turn="auto")
    assert angle == pytest.approx(-20, abs=0.5)
    assert np.ptp(back[0].vertices, axis=0) == pytest.approx([10, 4, 3], rel=0.03)
    assert straighten(sample("boule")) == 0
    # Une tasse suit son anse.
    cup = [trimesh.creation.cylinder(radius=4, height=9, sections=96), _box((4, 0.2, 5), (5, 0, 0))]
    assert straighten(adjust(cup, turn=30)[0]) == pytest.approx(-30, abs=1)
    assert straighten([_box((10, 4, 3))]) == 0


def test_turn_stretch_trim() -> None:
    done, _ = adjust([_box((10, 4, 4))], turn=90, stretch=(1, 1, 2), trim=0.25)
    assert np.ptp(done[0].vertices, axis=0) == pytest.approx([4, 10, 6])


def test_dust_is_dropped_but_not_an_eye() -> None:
    body, eye, dust = (
        _box((10, 10, 10)),
        _box((0.4, 0.4, 0.4), (0, -5, 2)),
        _box((0.4,) * 3, (0, 0, 30)),
    )
    joined = trimesh.util.concatenate([body, eye, dust])
    kept, count = drop_dust([joined])
    assert count == 1
    assert sum(len(m.faces) for m in kept) == 24
    made = generate([joined], Options(size=10, seal=True))
    assert made.size_mm[2] == pytest.approx(80, abs=2)
    assert any("isolé" in w for w in made.warnings)


def test_a_shell_without_bottom_is_filled() -> None:
    """Une surface ouverte et doublée, comme en rendent les services photo."""
    outer, inner = _box((10, 10, 10)), _box((9.8, 9.8, 9.8))
    shell = [np.asarray(m.triangles)[m.face_normals[:, 2] > -0.5] for m in (outer, inner)]
    triangles = np.concatenate(shell)
    mesh = trimesh.Trimesh(triangles.reshape(-1, 3), np.arange(len(triangles) * 3).reshape(-1, 3))
    grey = [resolve_color("gris clair")]
    assert build_form([mesh], 10, grey, 1, seal=True).fine.mean() > 0.9
    # Une tasse ouverte vers le haut reste creuse.
    cup = trimesh.creation.annulus(r_min=4, r_max=5, height=10)
    assert build_form([cup], 10, grey, 1, seal=True).fine.mean() < 0.4


def test_volumes_become_bricks() -> None:
    volumes = [
        Volume(shape="box", size=(10, 6, 5), color="blanc"),
        Volume(shape="roof", size=(12, 8, 4), at=(0, 0, 5), color="rouge"),
        Volume(shape="cylinder", axis="x", size=(3, 2, 2), at=(6, 0, 1), color="noir"),
    ]
    made = generate(build(volumes), Options(size=24))
    assert set(made.colors) == {"blanc", "rouge", "noir"}
    assert made.fidelity > 0.8
    for shape in ("cylinder", "ellipsoid", "cone", "wedge", "box"):
        mesh = build([Volume(shape=shape, size=(4, 6, 8), at=(1, 2, 3), top=0.5)])[0]  # type: ignore[arg-type]
        assert mesh.bounds[0] == pytest.approx([-1, -1, 3], abs=0.05)
        assert mesh.bounds[1] == pytest.approx([3, 5, 11], abs=0.05)
    tube = build([Volume(shape="cylinder", size=(10, 10, 6), hollow=0.7)])
    assert generate(tube, Options(size=20)).fidelity > 0.75
    with pytest.raises(BrickFactoryError, match="hollow"):
        build([Volume(shape="cone", size=(1, 1, 1), hollow=0.5)])
    with pytest.raises(BrickFactoryError, match="1 à 200"):
        build([])
