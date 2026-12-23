from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from brick_factory import desktop
from brick_factory.config import REPO_ROOT, Settings, get_settings


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    """Réglages isolés dans un dossier temporaire, sans clé ni outil configuré."""
    for var in (
        "REBRICKABLE_API_KEY",
        "BRICK_FACTORY_REBRICKABLE_API_KEY",
        "HF_TOKEN",
        "BRICK_FACTORY_HF_TOKEN",
        "TRIPO_API_KEY",
        "BRICK_FACTORY_TRIPO_API_KEY",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("BRICK_FACTORY_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("BRICK_FACTORY_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("BRICK_FACTORY_PROJECTS_DIR", str(tmp_path / "projects"))
    monkeypatch.setenv("BRICK_FACTORY_BACKUP_DIR", str(tmp_path / "sauvegardes"))
    monkeypatch.setattr(desktop, "app_path", lambda: tmp_path / "Brick Factory.app")
    monkeypatch.chdir(tmp_path)  # pas de .env du dépôt
    get_settings.cache_clear()
    yield get_settings()
    get_settings.cache_clear()


@pytest.fixture
def repo_root() -> Path:
    return REPO_ROOT
