import json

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
