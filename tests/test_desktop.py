"""App Mac : construite au bon moment, posée sans rien écraser, et moteur démarré pour elle."""

import json
import plistlib
from collections.abc import Callable
from pathlib import Path

import pytest
from typer.testing import CliRunner

from brick_factory import __version__, desktop
from brick_factory.api import launcher
from brick_factory.cli import app
from brick_factory.config import Settings
from brick_factory.errors import BrickFactoryError


@pytest.fixture
def sources(tmp_path: Path) -> Path:
    folder = tmp_path / "desktop"
    (folder / "src-tauri" / "target").mkdir(parents=True)
    (folder / "src-tauri" / "main.rs").write_text("fn main() {}")
    return folder


def _bundle(path: Path, identifier: str = desktop.BUNDLE_ID) -> Path:
    (path / "Contents" / "Resources").mkdir(parents=True)
    info = plistlib.dumps({"CFBundleIdentifier": identifier})
    (path / "Contents" / "Info.plist").write_bytes(info)
    return path


def test_rebuilt_only_when_sources_change(
    sources: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(desktop.sys, "platform", "linux")  # rien à signer dans ce faux paquet
    built = _bundle(tmp_path / "neuve.app")
    installed = tmp_path / "Applications" / "Brick Factory.app"
    assert not desktop.is_current(installed, sources)
    for _ in range(2):  # la reposer remplace l'ancienne
        desktop._place(built, installed, desktop.sources_digest(sources))
    assert desktop.is_current(installed, sources)
    assert [p.name for p in installed.parent.iterdir()] == [installed.name]

    (sources / "src-tauri" / "target" / "essai").write_text("produit de la compilation")
    assert desktop.is_current(installed, sources)
    (sources / "src-tauri" / "main.rs").write_text("fn main() { }")
    assert not desktop.is_current(installed, sources)


def test_install(sources: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(desktop.sys, "platform", "darwin")
    monkeypatch.setattr(desktop, "_check_tools", lambda say, run: {})
    installed = sources.parent / "Applications" / "Brick Factory.app"
    monkeypatch.setattr(desktop, "app_path", lambda: installed)
    placed: list[Path] = []
    monkeypatch.setattr(desktop, "_place", lambda built, app, digest: placed.append(app))
    commands: list[str] = []

    def install() -> Path:
        return desktop.install(
            lambda _: None, sources=sources, run=lambda c, _f, _e: commands.append(" ".join(c))
        )

    assert install() == installed
    assert commands == ["npm ci --no-audit --no-fund", "npm run build"]
    assert placed == [installed]

    _bundle(installed, "com.autre.app")
    with pytest.raises(BrickFactoryError, match="pas notre app"):
        install()
    assert len(placed) == 1


def test_engine_answers_the_app(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(launcher, "ensure_running", lambda _: {"version": __version__})
    done = CliRunner().invoke(app, ["app", "engine"])
    assert done.exit_code == 0, done.output
    assert json.loads(done.output) == {
        "url": launcher.base_url(settings),
        "version": __version__,
        "projects_dir": str(settings.projects_dir),
        "backup_dir": str(settings.backup_dir),
    }

    def fail(_: Settings) -> None:
        raise BrickFactoryError("visionneuse non compilée")

    monkeypatch.setattr(launcher, "ensure_running", fail)
    done = CliRunner().invoke(app, ["app", "engine"])
    assert done.exit_code == 1
    assert done.stderr.strip() == "visionneuse non compilée"


#: La vraie fonction : les tests la remplacent par un dossier temporaire (conftest).
_app_path: Callable[[], Path] = desktop.app_path


def test_falls_back_when_a_folder_is_locked(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mine, shared = tmp_path / "compte", tmp_path / "mac"
    locked: set[Path] = set()
    monkeypatch.setattr(desktop, "app_path", _app_path)
    monkeypatch.setattr(desktop, "app_folders", lambda: (mine, shared))
    monkeypatch.setattr(desktop, "_writable", lambda folder: folder not in locked)
    name = f"{desktop.APP_TITLE}.app"
    assert desktop.app_path() == mine / name
    locked.add(mine)
    assert desktop.app_path() == shared / name

    _bundle(shared / name)
    locked.clear()
    assert desktop.app_path() == shared / name  # déjà installée là : on la met à jour sur place

    locked.update((mine, shared))
    monkeypatch.setattr(desktop.sys, "platform", "darwin")
    with pytest.raises(BrickFactoryError, match="ne peut pas écrire"):
        desktop.install(lambda _: None, run=lambda *_: pytest.fail("compilation lancée"))


def test_writable_folder_may_not_exist_yet(tmp_path: Path) -> None:
    assert desktop._writable(tmp_path / "a" / "b")
    (tmp_path / "fichier").write_text("")
    assert not desktop._writable(tmp_path / "fichier")
