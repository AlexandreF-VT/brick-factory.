"""Sauvegardes : tous les projets, l'index et les profils calibrés dans un seul fichier zip.

Une sauvegarde contient le dossier des projets, une copie cohérente de la base (faite par
SQLite, même si la visionneuse tourne) et ``profiles/calibrations``. Elle ne contient ni
``.env`` (clés des services), ni la clé de validation, ni ce qui se retélécharge.

**Restaurer n'autorise jamais une impression** : les validations de la sauvegarde sont
retirées, sinon une validation déjà utilisée pourrait resservir. La clé de validation du Mac
n'est ni sauvegardée ni remplacée.
"""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
import tempfile
import zipfile
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any

from brick_factory import __version__
from brick_factory.config import Settings
from brick_factory.errors import BrickFactoryError
from brick_factory.project.store import Store, _iso, _now

FORMAT = 1
MANIFEST = "sauvegarde.json"
DATABASE = "brick_factory.db"
KEEP_AUTO = 5
"""Sauvegardes automatiques gardées. Celles demandées à la main ne sont jamais effacées."""
AUTO_EVERY = timedelta(days=7)

_AUTO = "auto"
_NAME = re.compile(r"brick-factory-(\d{4}-\d\d-\d\d-\d{6})(?:-\d+)?(-auto)?\.zip")
#: Déjà compressés : les recompresser ne ferait que perdre du temps.
_PACKED = frozenset({".zip", ".3mf", ".png", ".jpg", ".jpeg", ".pdf", ".glb", ".io", ".webp"})


@dataclass(frozen=True, slots=True)
class Backup:
    path: Path
    size: int
    created_at: datetime
    auto: bool


@dataclass(frozen=True, slots=True)
class Restored:
    projects: int
    created_at: str
    safety: Path
    """Sauvegarde de l'état d'avant, faite juste avant de restaurer."""


def _calibrations(settings: Settings) -> Path:
    return settings.profiles_dir / "calibrations"


def _files(root: Path) -> Iterator[Path]:
    """Fichiers à garder. Les noms cachés (``.DS_Store``, travaux en cours) sont ignorés."""
    for path in sorted(root.rglob("*")):
        hidden = any(part.startswith(".") for part in path.relative_to(root).parts)
        if not hidden and path.is_file() and not path.is_symlink():
            yield path


def create(settings: Settings, folder: Path | None = None, *, auto: bool = False) -> Backup:
    """Écrit une sauvegarde, la relit pour la contrôler, puis lui donne son nom définitif."""
    store = Store(settings)
    folder = (folder or settings.backup_dir).expanduser().resolve()
    if folder.is_relative_to(settings.projects_dir.resolve()):
        raise BrickFactoryError("ranger la sauvegarde hors du dossier des projets")
    now = datetime.now()
    stem = f"brick-factory-{now:%Y-%m-%d-%H%M%S}"
    suffix = f"-{_AUTO}.zip" if auto else ".zip"
    draft = folder / f".{stem}.en-cours"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="brick-factory-") as temporary:
            database = Path(temporary) / DATABASE
            _copy_database(store.path, database)
            _write(draft, settings, database, len(store.projects()))
        with zipfile.ZipFile(draft) as archive:
            if (broken := archive.testzip()) is not None:
                raise BrickFactoryError(f"sauvegarde abîmée à l'écriture : {broken}")
        path, count = folder / f"{stem}{suffix}", 1
        while path.exists():
            count += 1
            path = folder / f"{stem}-{count}{suffix}"
        draft.rename(path)
    except OSError as error:
        raise BrickFactoryError(f"sauvegarde impossible dans {folder} : {error}") from error
    finally:
        draft.unlink(missing_ok=True)
    if auto:
        for old in [b for b in listing(settings, folder) if b.auto][KEEP_AUTO:]:
            old.path.unlink(missing_ok=True)
    return Backup(path, path.stat().st_size, now, auto)


def _copy_database(source: Path, target: Path) -> None:
    """Copie par SQLite : cohérente même pendant une écriture, et sûre pour les lecteurs."""
    with (
        closing(sqlite3.connect(source, timeout=10)) as old,
        closing(sqlite3.connect(target, timeout=10)) as new,
    ):
        old.backup(new)


def _write(path: Path, settings: Settings, database: Path, projects: int) -> None:
    manifest = {
        "app": "brick-factory",
        "format": FORMAT,
        "version": __version__,
        "created_at": _iso(_now()),
        "projects": projects,
        "projects_dir": str(settings.projects_dir),
    }
    sources = (("projects", settings.projects_dir), ("calibrations", _calibrations(settings)))
    # strict_timestamps : un fichier daté d'avant 1980 ne doit pas tout arrêter.
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False) as archive:
        archive.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=2))
        archive.write(database, DATABASE)
        for label, root in sources:
            for file in _files(root):
                packed = file.suffix.lower() in _PACKED
                archive.write(
                    file,
                    f"{label}/{file.relative_to(root).as_posix()}",
                    zipfile.ZIP_STORED if packed else zipfile.ZIP_DEFLATED,
                )


def listing(settings: Settings, folder: Path | None = None) -> list[Backup]:
    """Sauvegardes du dossier, la plus récente d'abord."""
    folder = folder or settings.backup_dir
    found = []
    for path in folder.glob("brick-factory-*.zip"):
        if match := _NAME.fullmatch(path.name):
            moment = datetime.strptime(match[1], "%Y-%m-%d-%H%M%S")
            found.append(Backup(path, path.stat().st_size, moment, match[2] is not None))
    return sorted(found, key=lambda b: (b.created_at, b.path.stat().st_mtime_ns), reverse=True)


def create_if_due(settings: Settings) -> Backup | None:
    """Sauvegarde automatique de l'app : au plus une par semaine, et rien s'il n'y a rien."""
    recent = listing(settings)
    if recent and datetime.now() - recent[0].created_at < AUTO_EVERY:
        return None
    return create(settings, auto=True) if Store(settings).projects() else None


def _read_manifest(archive: zipfile.ZipFile) -> dict[str, Any]:
    try:
        manifest: dict[str, Any] = json.loads(archive.read(MANIFEST))
        known = manifest["app"] == "brick-factory"
        number = int(manifest["format"])
    except (KeyError, TypeError, ValueError) as error:
        raise BrickFactoryError("ce fichier n'est pas une sauvegarde Brick Factory") from error
    if not known:
        raise BrickFactoryError("ce fichier n'est pas une sauvegarde Brick Factory")
    if number > FORMAT:
        raise BrickFactoryError("sauvegarde faite par une version plus récente : mettre à jour")
    return manifest


def _extract(archive: zipfile.ZipFile, target: Path) -> None:
    for entry in archive.infolist():
        parts = PurePosixPath(entry.filename).parts
        if entry.filename.startswith("/") or ".." in parts or "\\" in entry.filename:
            raise BrickFactoryError(f"sauvegarde refusée, chemin suspect : {entry.filename}")
    archive.extractall(target)


def restore(settings: Settings, file: Path) -> Restored:
    """Remplace les projets et l'index par ceux de la sauvegarde.

    L'état actuel est d'abord sauvegardé. Tout est extrait et contrôlé avant de toucher
    aux projets ; si une étape échoue ensuite, les dossiers d'avant sont remis en place.
    """
    store = Store(settings)
    work = settings.projects_dir / ".restauration"
    if work.exists():
        raise BrickFactoryError(f"une restauration interrompue a laissé {work} : le vérifier")
    try:
        with zipfile.ZipFile(file.expanduser()) as archive:
            manifest = _read_manifest(archive)
            safety = create(settings)
            _extract(archive, work / "new")
        new, old = work / "new", work / "old"
        old.mkdir()
        incoming = new / "projects"
        incoming.mkdir(exist_ok=True)
        _relocate(incoming, str(manifest["projects_dir"]), str(settings.projects_dir))
        projects = _disarm(new / DATABASE)
        _swap(settings.projects_dir, incoming, old, store.path, new / DATABASE)
        target = _calibrations(settings)
        if (new / "calibrations").is_dir():
            shutil.copytree(new / "calibrations", target, dirs_exist_ok=True)
    except (OSError, zipfile.BadZipFile, sqlite3.Error, KeyError) as error:
        _discard(work)
        raise BrickFactoryError(f"restauration impossible : {error}") from error
    except BrickFactoryError:
        _discard(work)
        raise
    shutil.rmtree(work, ignore_errors=True)
    with store._db() as db:
        store._log(db, "restored", file=file.name, created_at=manifest["created_at"])
    return Restored(projects, str(manifest["created_at"]), safety.path)


def _discard(work: Path) -> None:
    """Efface le dossier de travail, sauf s'il contient encore d'anciens projets."""
    old = work / "old"
    if not old.is_dir() or not any(old.iterdir()):
        shutil.rmtree(work, ignore_errors=True)


def _swap(projects: Path, incoming: Path, old: Path, live: Path, database: Path) -> None:
    def visible(folder: Path) -> list[Path]:
        return [p for p in folder.iterdir() if not p.name.startswith(".")]

    removed: list[Path] = []
    added: list[Path] = []
    try:
        for path in visible(projects):
            path.rename(old / path.name)
            removed.append(path)
        for path in visible(incoming):
            path.rename(projects / path.name)
            added.append(projects / path.name)
        _copy_database(database, live)  # une seule transaction : tout ou rien
    except BaseException:
        for path in added:
            path.rename(incoming / path.name)
        for path in removed:
            (old / path.name).rename(path)
        raise


def _disarm(database: Path) -> int:
    """Retire toutes les validations de la base restaurée. Renvoie le nombre de projets."""
    now = _iso(_now())
    with closing(sqlite3.connect(database)) as db, db:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master")}
        for table in ("approvals", "print_approvals"):
            if table in tables:
                db.execute(f"UPDATE {table} SET revoked_at = ? WHERE revoked_at IS NULL", (now,))
        hidden = " WHERE id NOT IN (SELECT project_id FROM trash)" if "trash" in tables else ""
        return int(db.execute(f"SELECT COUNT(*) FROM projects{hidden}").fetchone()[0])


def _relocate(projects: Path, before: str, after: str) -> None:
    """Notices et plateaux notent des chemins complets : les adapter à ce Mac.

    Les dossiers de versions ne sont pas touchés, leur empreinte doit rester la même.
    """
    if before == after:
        return
    old, new = (json.dumps(text, ensure_ascii=False)[1:-1] for text in (before, after))
    for kind in ("notices", "fabrication"):
        for path in projects.glob(f"*/{kind}/**/*.json"):
            text = path.read_text(encoding="utf-8")
            if (moved := text.replace(f'"{old}/', f'"{new}/')) != text:
                path.write_text(moved, encoding="utf-8")
