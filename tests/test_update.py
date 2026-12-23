import subprocess
from pathlib import Path

import pytest

from brick_factory import update as updating
from brick_factory.config import Settings
from brick_factory.errors import BrickFactoryError
from brick_factory.project import backup


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(updating, "_program", lambda name: name)
    folder = tmp_path / "depot"
    folder.mkdir()
    for name in updating.REWRITTEN:
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text("{}")
    (folder / "code.py").write_text("a")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    for command in (["init", "-q"], ["add", "."], ["commit", "-qm", "x", "--no-gpg-sign"]):
        subprocess.run([*git, *command], cwd=folder, check=True)
    return folder


def test_order(settings: Settings, repo: Path) -> None:
    for name in updating.REWRITTEN:
        (repo / name).write_text("réécrit par un outil")
    calls: list[str] = []
    updating.update(settings, lambda _: None, repo=repo, run=lambda c, _: calls.append(" ".join(c)))
    assert calls[:5] == [
        "git checkout -- desktop/src-tauri/Cargo.toml viewer/package-lock.json",
        "git pull --ff-only",
        "uv sync --all-extras",
        "npm ci --no-audit --no-fund",
        "npm run build",
    ]
    assert len(backup.listing(settings)) == 1


def test_never_touches_edited_files(settings: Settings, repo: Path) -> None:
    (repo / "code.py").write_text("modifié")
    (repo / updating.REWRITTEN[0]).write_text("réécrit par un outil")
    with pytest.raises(BrickFactoryError, match=r"code\.py"):
        updating.update(settings, lambda _: None, repo=repo, run=lambda *_: pytest.fail("lancé"))


def test_stops_at_first_failure(tmp_path: Path) -> None:
    with pytest.raises(BrickFactoryError, match="false"):
        updating._run(["false"], tmp_path)
