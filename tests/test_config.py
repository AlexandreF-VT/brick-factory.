from pathlib import Path

import pytest

from brick_factory.config import Settings, find_tool


def test_defaults_use_env(settings: Settings, tmp_path: Path) -> None:
    assert settings.data_dir == tmp_path / "data"
    assert settings.rebrickable_api_key is None
    assert settings.printer_adapter == "simulated"
    settings.ensure_dirs()
    assert settings.data_dir.is_dir()


def test_rebrickable_key_alias(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("REBRICKABLE_API_KEY", "secret-key")
    key = Settings().rebrickable_api_key
    assert key is not None
    assert key.get_secret_value() == "secret-key"
    assert "secret-key" not in repr(Settings())


def test_find_tool_explicit_path(settings: Settings, tmp_path: Path) -> None:
    fake = tmp_path / "BambuStudio"
    fake.write_text("")
    configured = settings.model_copy(update={"bambu_studio": fake})
    assert find_tool("bambu_studio", configured) == fake


def test_find_tool_missing_explicit_path(settings: Settings, tmp_path: Path) -> None:
    configured = settings.model_copy(update={"leocad": tmp_path / "absent"})
    assert find_tool("leocad", configured) is None


def test_backup_dir_accepts_home(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BRICK_FACTORY_BACKUP_DIR", "~/Dropbox/Brick Factory")
    assert Settings().backup_dir == Path.home() / "Dropbox" / "Brick Factory"
