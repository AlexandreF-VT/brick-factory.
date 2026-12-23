"""Sauvegarder puis restaurer : rien ne se perd, et aucune validation ne ressort."""

import json
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from typer.testing import CliRunner

from brick_factory.cli import app
from brick_factory.config import Settings
from brick_factory.errors import BrickFactoryError
from brick_factory.project import backup
from brick_factory.project.model import Brick, place
from brick_factory.project.prints import PrintDesk
from brick_factory.project.store import Store, Version


@pytest.fixture(autouse=True)
def own_profiles(settings: Settings, tmp_path: Path) -> None:
    settings.profiles_dir = tmp_path / "profiles"
    (settings.profiles_dir / "calibrations").mkdir(parents=True)


def _tower(store: Store, name: str = "Tour") -> Version:
    store.create_project(name)
    model = place(name, [Brick(part="3001")])
    return store.add_version(name, model, model.to_ldraw(), note="première")


def test_round_trip(settings: Settings) -> None:
    store = Store(settings)
    version = _tower(store)
    calibration = settings.profiles_dir / "calibrations" / "x2d.toml"
    calibration.write_text("a = 1")
    (settings.projects_dir / ".DS_Store").write_text("x")
    saved = backup.create(settings)
    with zipfile.ZipFile(saved.path) as archive:
        names = archive.namelist()
    assert "projects/tour/versions/v001/model.json" in names
    assert not [n for n in names if ".DS_Store" in n or ".env" in n or "approval_key" in n]

    _tower(store, "Après")
    model = store.version_dir("tour", 1) / "model.json"
    model.write_text("abîmé")
    calibration.unlink()

    done = backup.restore(settings, saved.path)
    assert done.projects == 1
    assert [p.id for p in store.projects()] == ["tour"]
    assert store.version("tour") == version
    assert store.current_digest(version) == version.digest
    assert not (settings.projects_dir / "apres").exists()
    assert not (settings.projects_dir / ".restauration").exists()
    assert calibration.read_text() == "a = 1"

    # L'état d'avant la restauration n'est pas perdu non plus.
    backup.restore(settings, done.safety)
    assert {p.id for p in store.projects()} == {"tour", "apres"}


def test_restore_never_brings_back_an_approval(settings: Settings) -> None:
    store = Store(settings)
    version = _tower(store)
    PrintDesk(store)
    store.approve(version, version.digest)
    with store._db() as db:
        db.execute("INSERT INTO print_approvals VALUES ('a', 'tour', 1, 1, '{}', NULL, NULL)")
    settings.approval_key_file.write_text("clé du Mac")
    saved = backup.create(settings)
    assert store.approval_status(version).valid  # sauvegarder ne change rien

    backup.restore(settings, saved.path)
    assert store.approval_status(version).status == "revoked"
    with store._db() as db:
        row = db.execute("SELECT revoked_at FROM print_approvals").fetchone()
    assert row["revoked_at"] is not None
    assert settings.approval_key_file.read_text() == "clé du Mac"


def test_paths_follow_to_another_mac(settings: Settings, tmp_path: Path) -> None:
    store = Store(settings)
    _tower(store)
    before = settings.projects_dir
    notice = before / "tour" / "notices" / "v001" / "notice.json"
    notice.parent.mkdir(parents=True)
    notice.write_text(json.dumps({"pdf": str(notice.with_suffix(".pdf"))}))
    saved = backup.create(settings)

    other = settings.model_copy(
        update={"projects_dir": tmp_path / "été" / "projets", "data_dir": tmp_path / "autre"}
    )
    backup.restore(other, saved.path)
    moved = other.projects_dir / "tour" / "notices" / "v001" / "notice.json"
    assert json.loads(moved.read_text(encoding="utf-8"))["pdf"] == str(moved.with_suffix(".pdf"))


def test_failure_puts_everything_back(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    store = Store(settings)
    _tower(store)
    saved = backup.create(settings)
    _tower(store, "Après")
    copy = backup._copy_database

    def fail(source: Path, target: Path) -> None:
        if target == store.path:
            raise OSError("disque plein")
        copy(source, target)

    monkeypatch.setattr(backup, "_copy_database", fail)
    with pytest.raises(BrickFactoryError, match="disque plein"):
        backup.restore(settings, saved.path)
    assert {p.id for p in store.projects()} == {"tour", "apres"}
    assert store.version_dir("tour", 1).is_dir() and store.version_dir("apres", 1).is_dir()
    assert not (settings.projects_dir / ".restauration").exists()


def test_refuses_foreign_or_unsafe_files(settings: Settings, tmp_path: Path) -> None:
    _tower(Store(settings))
    text = tmp_path / "texte.zip"
    text.write_text("rien")
    foreign = tmp_path / "autre.zip"
    with zipfile.ZipFile(foreign, "w") as archive:
        archive.writestr("a.txt", "a")
    good = backup.create(settings).path
    unsafe = tmp_path / "piege.zip"
    unsafe.write_bytes(good.read_bytes())
    with zipfile.ZipFile(unsafe, "a") as archive:
        archive.writestr("projects/../../dehors.txt", "x")
    for path in (text, foreign, unsafe, tmp_path / "absent.zip"):
        with pytest.raises(BrickFactoryError):
            backup.restore(settings, path)
    assert [p.id for p in Store(settings).projects()] == ["tour"]
    assert not (settings.projects_dir / ".restauration").exists()


def test_not_inside_projects(settings: Settings) -> None:
    with pytest.raises(BrickFactoryError, match="hors du dossier"):
        backup.create(settings, settings.projects_dir / "zip")


def test_automatic_backups(settings: Settings) -> None:
    assert backup.create_if_due(settings) is None  # aucun projet
    _tower(Store(settings))
    folder = settings.backup_dir
    folder.mkdir(parents=True)
    by_hand = folder / "brick-factory-2020-01-01-000000.zip"
    by_hand.write_text("à garder")
    for days in range(10, 17):
        old = datetime.now() - timedelta(days=days)
        (folder / f"brick-factory-{old:%Y-%m-%d-%H%M%S}-auto.zip").write_text("vieux")
    made = backup.create_if_due(settings)
    assert made is not None and made.auto
    assert backup.create_if_due(settings) is None  # moins d'une semaine
    found = backup.listing(settings)
    assert found[0].path == made.path
    assert sum(b.auto for b in found) == backup.KEEP_AUTO
    assert by_hand.is_file()


def test_commands(settings: Settings) -> None:
    runner = CliRunner()
    _tower(Store(settings))
    assert "Aucune" in runner.invoke(app, ["backup", "list"]).output
    assert runner.invoke(app, ["backup", "create"]).exit_code == 0
    path = backup.listing(settings)[0].path
    assert path.name in runner.invoke(app, ["backup", "list"]).output.replace("\n", "")
    assert runner.invoke(app, ["backup", "restore", str(path)], input="n\n").exit_code == 1
    assert len(backup.listing(settings)) == 1  # refusé : rien n'a commencé
    done = runner.invoke(app, ["backup", "restore", str(path), "--yes"])
    assert done.exit_code == 0, done.output
    assert "1 projets" in done.output
