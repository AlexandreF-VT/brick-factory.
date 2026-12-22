import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from brick_factory import __version__
from brick_factory.cli import app
from brick_factory.config import Settings

runner = CliRunner()


def test_version() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert __version__ in result.output


def test_doctor_json(settings: Settings) -> None:
    result = runner.invoke(app, ["doctor", "--json"])
    assert result.exit_code == 0
    assert json.loads(result.output)["total"] >= 10


def test_doctor_strict_fails_without_key(settings: Settings) -> None:
    result = runner.invoke(app, ["doctor", "--strict"])
    assert result.exit_code == 1


def test_nominal() -> None:
    result = runner.invoke(app, ["nominal"])
    assert result.exit_code == 0
    assert "pitch" in result.output


def test_paths(settings: Settings) -> None:
    result = runner.invoke(app, ["paths"])
    assert result.exit_code == 0
    assert str(settings.data_dir) in result.output


def test_part_list() -> None:
    result = runner.invoke(app, ["part", "list", "--family", "slope"])
    assert result.exit_code == 0
    assert "slope45_2x2" in result.output


def test_part_build(tmp_path: Path) -> None:
    pytest.importorskip("cadquery")
    out = tmp_path / "b.stl"
    result = runner.invoke(app, ["part", "build", "3005", "--out", str(out), "--nominal"])
    assert result.exit_code == 0, result.output
    assert out.exists()


def test_part_build_unknown() -> None:
    pytest.importorskip("cadquery")
    result = runner.invoke(app, ["part", "build", "nope"])
    assert result.exit_code == 1


def test_calibration_bad_center() -> None:
    pytest.importorskip("cadquery")
    result = runner.invoke(app, ["calibration", "generate", "M1", "--center", "stud"])
    assert result.exit_code == 2


def test_set_import_needs_the_ldraw_library(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("brick_factory.doctor.ldraw_root", lambda *_: None)
    result = runner.invoke(app, ["set", "import", "9001"])
    assert result.exit_code == 1
    assert "bf setup ldraw" in result.output


def test_model_generate_and_check(settings: Settings) -> None:
    pytest.importorskip("trimesh")
    args = ["model", "generate", "Tour ronde", "--example", "tour", "--size", "10"]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    assert "projet tour-ronde, version 1" in result.output
    assert "Contrôles réussis" in result.output
    assert runner.invoke(app, ["model", "check", "tour-ronde"]).exit_code == 0
    wrong = runner.invoke(app, [*args[:-1], "1000"])
    assert wrong.exit_code == 2
    assert "size" in wrong.output
