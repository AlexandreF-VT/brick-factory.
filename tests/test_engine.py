"""Forme 3D → briques : les dix formes de référence du plan, couleurs, formats, réglages."""

from pathlib import Path
from typing import Any

import numpy as np
import pytest

from brick_factory.checks.report import check_model
from brick_factory.engine.form import build_form, load_mesh
from brick_factory.engine.generate import Options, generate, generate_file
from brick_factory.engine.samples import SAMPLES, sample
from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.geometry.voxels import solid_grid
from brick_factory.parts.colors import resolve_color
from brick_factory.project.model import place

pytest.importorskip("scipy")
trimesh = pytest.importorskip("trimesh")


def _small(name: str, **options: Any) -> Any:
    return generate(sample(name), Options(size=options.pop("size", 16), tries=2, **options))


@pytest.mark.parametrize("name", SAMPLES)
def test_reference_shapes_can_be_built(name: str) -> None:
    """Critère du plan : aucune pièce flottante, aucune collision ; et le modèle tient."""
    made = _small(name)
    check = check_model(place(name, made.bricks))
    assert not {p.kind for p in check.problems} & {
        "collision",
        "floating",
        "separate",
        "overloaded",
        "tipping",
    }
    assert made.fidelity > 0.7


def test_smooth_finish_uses_tiles_and_still_holds() -> None:
    made = _small("maison", finish="smooth")
    assert any(b.part.startswith("tile") for b in made.bricks)
    assert check_model(place("lisse", made.bricks)).status != "error"


def test_slopes_follow_the_roof() -> None:
    with_slopes, without = _small("maison", size=24), _small("maison", size=24, slopes=False)
    assert any(b.part.startswith("slope45") for b in with_slopes.bricks)
    assert not any("slope" in b.part for b in without.bricks)
    assert with_slopes.fidelity > without.fidelity


def test_colors() -> None:
    # En plus petit, les phares font moins d'un tenon et peuvent disparaître.
    assert set(_small("voiture", size=24).colors) == {"noir", "rouge", "jaune", "bleu clair"}
    assert _small("voiture", color="vert").colors == ["vert"]
    assert len(_small("voiture", max_colors=2).colors) == 2
    assert set(_small("arbre", colors=["blanc", "noir"]).colors) <= {"blanc", "noir"}


def test_same_request_gives_same_model() -> None:
    assert _small("arbre").bricks == _small("arbre").bricks


def test_hollow_saves_parts() -> None:
    cube = [trimesh.creation.box((20, 20, 16))]
    options = {"size": 20, "tries": 1}
    hollow = generate(cube, Options(**options))
    solid = generate(cube, Options(**options, hollow=False))
    assert len(hollow.bricks) < len(solid.bricks)
    assert hollow.fidelity == solid.fidelity == 1.0


def test_box_is_exact() -> None:
    made = generate([trimesh.creation.box((4, 2, 1.2))], Options(size=4))
    assert made.size_mm == (32, 16, 9.6)
    assert [b.part for b in made.bricks] == ["brick_2x4"]


@pytest.mark.parametrize("suffix", [".stl", ".obj", ".ply", ".glb", ".off", ".3mf"])
def test_formats_and_up_axis(tmp_path: Path, suffix: str) -> None:
    box = trimesh.creation.box((8, 4, 2.4))
    if suffix == ".glb":  # glTF : Y vers le haut
        box = trimesh.creation.box((8, 2.4, 4))
    path = tmp_path / f"forme{suffix}"
    box.export(path)
    made = generate_file(path, Options(size=8))
    assert made.size_mm == (64, 32, 19.2)


def test_texture_colors() -> None:
    from PIL import Image

    image = Image.new("RGB", (2, 1))
    image.putpixel((0, 0), (180, 0, 0))
    image.putpixel((1, 0), (30, 90, 168))
    box = trimesh.creation.box((8, 4, 2.4))
    uv = np.stack([(box.vertices[:, 0] + 4) / 8, np.full(len(box.vertices), 0.5)], axis=1)
    box.visual = trimesh.visual.TextureVisuals(uv=uv, image=image)
    form = build_form([box], 8, [resolve_color("rouge"), resolve_color("bleu")], 4)
    assert [c.name for c in form.colors] == ["rouge", "bleu"]
    assert (form.tint[0] == 0).all()
    assert (form.tint[-1] == 1).all()


def test_errors(tmp_path: Path) -> None:
    with pytest.raises(NotFoundError, match="introuvable"):
        load_mesh(tmp_path / "absent.stl")
    broken = tmp_path / "forme.stl"
    broken.write_text("rien")
    with pytest.raises(BrickFactoryError):
        load_mesh(broken)
    (tmp_path / "forme.step").write_text("x")
    with pytest.raises(BrickFactoryError, match="non lu"):
        load_mesh(tmp_path / "forme.step")
    with pytest.raises(NotFoundError, match="maison"):
        sample("licorne")


def test_detached_parts_are_reported() -> None:
    pair = [trimesh.creation.box((8, 8, 8)), trimesh.creation.box((2, 2, 2))]
    pair[1].apply_translation((0, 0, 12))
    made = generate(pair, Options(size=12))
    assert any("détachées" in w for w in made.warnings)
    assert check_model(place("x", made.bricks)).status != "error"


def test_solid_grid_ignores_a_hole() -> None:
    box = trimesh.creation.box((8, 8, 8))
    box.apply_translation((4, 4, 4))
    opened = np.asarray(box.triangles)[1:]
    grid = solid_grid(opened, (0, 0, 0), (1, 1, 1), (10, 10, 10))
    assert grid[:8, :8, :8].mean() > 0.9
    assert not grid[8:].any()


def test_a_fragile_hollow_model_is_rebuilt_solid(monkeypatch: pytest.MonkeyPatch) -> None:
    from brick_factory.checks.stability import Stability
    from brick_factory.engine import generate as module

    loads = iter([34.0, 1.2, 0.1])
    monkeypatch.setattr(module, "stability", lambda _: Stability("stable", next(loads)))
    options = Options(size=16, tries=2)
    result = generate(sample("boule"), options)
    assert any("intérieur plein" in w for w in result.warnings)
    assert next(loads, None) is None
