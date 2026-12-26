"""Projets, versions, validations et vue courante : SQLite + dossiers de versions.

``projects/<projet>/versions/v001/`` contient les fichiers d'une version
(``model.json``, ``model.ldr``) ; on ne les modifie jamais, chaque changement
crée la version suivante. La base ``<data_dir>/brick_factory.db`` garde l'index,
les validations et le journal. Le serveur MCP et l'API de la visionneuse sont
deux programmes séparés : ils se parlent par cette base.

**Garde-fou.** :meth:`Store.approve` est appelé par la visionneuse, au clic
d'Alexandre, et par rien d'autre : aucun outil MCP ne l'expose. Le jeton est lié
à l'empreinte des fichiers, à un usage (``kind``) et à une durée. Une validation
de modèle n'autorise pas une impression.
"""

from __future__ import annotations

import json
import re
import secrets
import shutil
import sqlite3
import unicodedata
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from brick_factory.config import Settings, get_settings
from brick_factory.errors import ApprovalError, BrickFactoryError, NotFoundError
from brick_factory.project.hashing import manifest, manifest_digest
from brick_factory.project.model import BrickModel

APPROVAL_TTL = timedelta(hours=24)
KIND_MODEL = "model"
"""Validation d'une version de modèle (P2). L'impression aura son propre usage (P6)."""

#: Dossiers déjà pris dans ``projects/``.
_RESERVED = frozenset({"parts", "calibration"})

_SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS versions (
    project_id TEXT NOT NULL REFERENCES projects(id),
    number INTEGER NOT NULL,
    note TEXT NOT NULL,
    digest TEXT NOT NULL,
    bricks INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (project_id, number)
);
CREATE TABLE IF NOT EXISTS approvals (
    token TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    kind TEXT NOT NULL,
    digest TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked_at TEXT
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    kind TEXT NOT NULL,
    detail TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS trash (
    project_id TEXT PRIMARY KEY REFERENCES projects(id),
    trashed_at TEXT NOT NULL,
    erased_at TEXT
);
CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


@dataclass(frozen=True, slots=True)
class Project:
    id: str
    name: str
    created_at: str
    latest: int
    """Dernière version (0 : projet vide)."""


@dataclass(frozen=True, slots=True)
class Trashed:
    """Projet dans la corbeille : invisible partout ailleurs, mais ses fichiers sont là."""

    id: str
    name: str
    trashed_at: str


@dataclass(frozen=True, slots=True)
class Version:
    project_id: str
    number: int
    note: str
    digest: str
    bricks: int
    created_at: str


@dataclass(frozen=True, slots=True)
class ApprovalStatus:
    """État d'une validation, sans le jeton."""

    status: str
    """``none``, ``valid``, ``expired``, ``revoked`` ou ``modified``."""
    approved_at: str | None = None
    expires_at: str | None = None

    @property
    def valid(self) -> bool:
        return self.status == "valid"


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")


def version_digest(folder: Path) -> str:
    """Empreinte d'une version. Les fichiers cachés (.DS_Store du Finder) ne comptent pas."""
    files = [p for p in folder.rglob("*") if p.is_file() and not p.name.startswith(".")]
    return manifest_digest(manifest(files, folder))


def slugify(name: str) -> str:
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:60].strip("-")


class Store:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.settings.ensure_dirs()
        self.path = self.settings.data_dir / "brick_factory.db"
        with self._db() as db:
            db.executescript(_SCHEMA)

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        """Une connexion par opération : validée à la sortie, annulée sur erreur."""
        db = sqlite3.connect(self.path, timeout=10)
        try:
            db.row_factory = sqlite3.Row
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def _log(db: sqlite3.Connection, event: str, **detail: Any) -> None:
        db.execute(
            "INSERT INTO events (at, kind, detail) VALUES (?, ?, ?)",
            (_iso(_now()), event, json.dumps(detail, ensure_ascii=False)),
        )

    # --- Projets -----------------------------------------------------------

    def create_project(self, name: str) -> Project:
        name = " ".join(name.split())
        slug = slugify(name)
        if not slug:
            raise BrickFactoryError("donner un nom au projet (lettres ou chiffres)")
        if slug in _RESERVED:
            raise BrickFactoryError(f"nom réservé : {slug}")
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute(
                "SELECT p.id, p.name, t.project_id IS NOT NULL AS trashed FROM projects p "
                "LEFT JOIN trash t ON t.project_id = p.id"
            ).fetchall()
            if any(not r["trashed"] and slug in (r["id"], slugify(r["name"])) for r in rows):
                raise BrickFactoryError(f"le projet « {slug} » existe déjà")
            # L'identifiant d'un projet supprimé ne ressert jamais : ses validations et ses
            # impressions passées ne doivent pas être prises pour celles du nouveau.
            taken, found, rank = {r["id"] for r in rows}, slug, 1
            while found in taken:
                rank += 1
                found = f"{slug[:55].rstrip('-')}-{rank}"
            db.execute("INSERT INTO projects VALUES (?, ?, ?)", (found, name, _iso(_now())))
            self._log(db, "project_created", project=found)
        return self.project(found)

    def projects(self) -> list[Project]:
        with self._db() as db:
            rows = db.execute(
                "SELECT p.*, COALESCE(MAX(v.number), 0) AS latest FROM projects p "
                "LEFT JOIN versions v ON v.project_id = p.id "
                "WHERE p.id NOT IN (SELECT project_id FROM trash) "
                "GROUP BY p.id ORDER BY MAX(COALESCE(v.created_at, p.created_at)) DESC, p.id"
            ).fetchall()
        return [Project(**dict(row)) for row in rows]

    def project(self, query: str) -> Project:
        """Projet par identifiant ou par nom."""
        slug = slugify(query)
        projects = self.projects()
        for project in projects:
            if project.id == slug:
                return project
        for project in projects:  # refait après une suppression : « tour-2 », nommé « Tour »
            if slug and slugify(project.name) == slug:
                return project
        known = ", ".join(p.id for p in projects) or "aucun"
        raise NotFoundError(f"projet inconnu : {query} (projets : {known})")

    # --- Corbeille ---------------------------------------------------------

    def trash(self, project_id: str) -> None:
        """Met un projet à la corbeille et retire ses validations. Ses fichiers restent."""
        found, now = self.project(project_id), _iso(_now())
        with self._db() as db:
            db.execute("INSERT INTO trash VALUES (?, ?, NULL)", (found.id, now))
            db.execute(
                "UPDATE approvals SET revoked_at = ? WHERE project_id = ? AND revoked_at IS NULL",
                (now, found.id),
            )
            self._log(db, "project_trashed", project=found.id)

    def trashed(self) -> list[Trashed]:
        """Corbeille, le dernier supprimé d'abord."""
        with self._db() as db:
            rows = db.execute(
                "SELECT p.id, p.name, t.trashed_at FROM trash t JOIN projects p "
                "ON p.id = t.project_id WHERE t.erased_at IS NULL ORDER BY t.rowid DESC"
            ).fetchall()
        return [Trashed(**dict(row)) for row in rows]

    def in_trash(self, project_id: str) -> Trashed:
        for project in self.trashed():
            if project.id == project_id:
                return project
        raise NotFoundError(f"ce projet n'est pas dans la corbeille : {project_id}")

    def restore(self, project_id: str) -> Project:
        found = self.in_trash(project_id)
        wanted = slugify(found.name)
        if any(wanted in (p.id, slugify(p.name)) for p in self.projects()):
            raise BrickFactoryError(
                f"un autre projet s'appelle « {found.name} » : le supprimer d'abord"
            )
        with self._db() as db:
            db.execute("DELETE FROM trash WHERE project_id = ?", (found.id,))
            self._log(db, "project_restored", project=found.id)
        return self.project(found.id)

    def erase(self, project_id: str) -> None:
        """Efface les fichiers d'un projet de la corbeille, pour de bon.

        Son nom reste dans la base : l'historique des impressions s'en sert encore.
        """
        found = self.in_trash(project_id)
        folder = self.settings.projects_dir / found.id
        try:
            if folder.is_dir():
                shutil.rmtree(folder)
        except OSError as error:
            raise BrickFactoryError(f"impossible d'effacer {folder} : {error}") from error
        with self._db() as db:
            db.execute(
                "UPDATE trash SET erased_at = ? WHERE project_id = ?", (_iso(_now()), found.id)
            )
            db.execute("DELETE FROM versions WHERE project_id = ?", (found.id,))
            self._log(db, "project_erased", project=found.id)

    def names(self) -> dict[str, str]:
        """Noms de tous les projets, même supprimés, pour l'historique."""
        with self._db() as db:
            return {r["id"]: r["name"] for r in db.execute("SELECT id, name FROM projects")}

    # --- Versions ----------------------------------------------------------

    def version_dir(self, project_id: str, number: int) -> Path:
        return self.settings.projects_dir / project_id / "versions" / f"v{number:03d}"

    def add_version(
        self,
        project: str,
        model: BrickModel,
        ldraw: str,
        note: str = "",
        files: Mapping[str, str | bytes] | None = None,
    ) -> Version:
        """Enregistre une version. ``files`` : fichiers joints (source et contrôle d'un set)."""
        found = self.project(project)
        with self._db() as db:
            # Verrou d'écriture : deux Claude ouverts ne prennent pas le même numéro.
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT COALESCE(MAX(number), 0) + 1 AS n FROM versions WHERE project_id = ?",
                (found.id,),
            ).fetchone()
            number = int(row["n"])
            folder = self.version_dir(found.id, number)
            if folder.exists():  # reste d'une écriture interrompue, jamais enregistrée
                shutil.move(folder, folder.with_name(f"{folder.name}-orphelin-{_now():%H%M%S%f}"))
            folder.mkdir(parents=True)
            (folder / "model.json").write_text(model.model_dump_json(indent=1), encoding="utf-8")
            (folder / "model.ldr").write_text(ldraw, encoding="utf-8")
            for name, content in (files or {}).items():
                data = content if isinstance(content, bytes) else content.encode("utf-8")
                (folder / name).write_bytes(data)
            version = Version(
                found.id, number, note, version_digest(folder), len(model.bricks), _iso(_now())
            )
            db.execute(
                "INSERT INTO versions VALUES (?, ?, ?, ?, ?, ?)",
                (found.id, number, note, version.digest, version.bricks, version.created_at),
            )
            self._log(db, "version_created", project=found.id, version=number)
        return version

    def versions(self, project_id: str) -> list[Version]:
        with self._db() as db:
            rows = db.execute(
                "SELECT * FROM versions WHERE project_id = ? ORDER BY number", (project_id,)
            ).fetchall()
        return [Version(**dict(row)) for row in rows]

    def version(self, project: str, number: int | None = None) -> Version:
        """Version demandée, ou la dernière."""
        found = self.project(project)
        versions = self.versions(found.id)
        if not versions:
            raise NotFoundError(f"le projet « {found.id} » n'a pas encore de modèle")
        if number is None:
            return versions[-1]
        for version in versions:
            if version.number == number:
                return version
        raise NotFoundError(
            f"version {number} inconnue ({found.id} va jusqu'à {versions[-1].number})"
        )

    def load_model(self, version: Version) -> BrickModel:
        path = self.version_dir(version.project_id, version.number) / "model.json"
        try:
            return BrickModel.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise BrickFactoryError(f"fichier de version illisible : {path}") from error

    def load_ldraw(self, version: Version) -> str:
        path = self.version_dir(version.project_id, version.number) / "model.ldr"
        try:
            return path.read_text(encoding="utf-8")
        except OSError as error:
            raise BrickFactoryError(f"fichier de version illisible : {path}") from error

    def load_files(self, version: Version, names: Iterable[str]) -> dict[str, str]:
        """Fichiers joints présents dans la version, tels qu'ils ont été écrits."""
        folder = self.version_dir(version.project_id, version.number)
        return {
            name: (folder / name).read_bytes().decode("utf-8")
            for name in names
            if (folder / name).is_file()
        }

    def attachments(self, version: Version) -> dict[str, bytes]:
        """Tous les fichiers joints : à recopier avec un modèle dont les pièces ne changent pas."""
        folder = self.version_dir(version.project_id, version.number)
        return {
            path.name: path.read_bytes()
            for path in sorted(folder.iterdir())
            if path.is_file()
            and path.name not in ("model.json", "model.ldr")
            and not path.name.startswith(".")
        }

    def current_digest(self, version: Version) -> str:
        """Empreinte des fichiers tels qu'ils sont maintenant sur le disque."""
        return version_digest(self.version_dir(version.project_id, version.number))

    # --- Validations -------------------------------------------------------

    def approve(
        self,
        version: Version,
        seen_digest: str,
        kind: str = KIND_MODEL,
        ttl: timedelta = APPROVAL_TTL,
    ) -> ApprovalStatus:
        """Crée le jeton. Réservé à une action d'Alexandre dans la visionneuse."""
        if seen_digest != version.digest or self.current_digest(version) != version.digest:
            raise ApprovalError("les fichiers ont changé depuis l'affichage : recharger la page")
        now = _now()
        with self._db() as db:
            self._revoke(db, version, kind, now)
            db.execute(
                "INSERT INTO approvals VALUES (?, ?, ?, ?, ?, ?, ?, NULL)",
                (
                    secrets.token_urlsafe(32),
                    version.project_id,
                    version.number,
                    kind,
                    version.digest,
                    _iso(now),
                    _iso(now + ttl),
                ),
            )
            self._log(db, "approved", project=version.project_id, version=version.number, kind=kind)
        return self.approval_status(version, kind)

    @staticmethod
    def _revoke(db: sqlite3.Connection, version: Version, kind: str, now: datetime) -> int:
        return db.execute(
            "UPDATE approvals SET revoked_at = ? "
            "WHERE project_id = ? AND version = ? AND kind = ? AND revoked_at IS NULL",
            (_iso(now), version.project_id, version.number, kind),
        ).rowcount

    def revoke(self, version: Version, kind: str = KIND_MODEL) -> ApprovalStatus:
        with self._db() as db:
            if self._revoke(db, version, kind, _now()):
                self._log(
                    db, "revoked", project=version.project_id, version=version.number, kind=kind
                )
        return self.approval_status(version, kind)

    def _latest_approval(self, version: Version, kind: str) -> sqlite3.Row | None:
        with self._db() as db:
            row: sqlite3.Row | None = db.execute(
                "SELECT * FROM approvals WHERE project_id = ? AND version = ? AND kind = ? "
                "ORDER BY rowid DESC LIMIT 1",
                (version.project_id, version.number, kind),
            ).fetchone()
        return row

    def approval_status(self, version: Version, kind: str = KIND_MODEL) -> ApprovalStatus:
        row = self._latest_approval(version, kind)
        if row is None:
            return ApprovalStatus("none")
        if row["revoked_at"] is not None:
            status = "revoked"
        elif row["digest"] != self.current_digest(version):
            status = "modified"
        elif datetime.fromisoformat(row["expires_at"]) <= _now():
            status = "expired"
        else:
            status = "valid"
        return ApprovalStatus(status, row["created_at"], row["expires_at"])

    def require_token(self, version: Version, kind: str) -> str:
        """Jeton valide pour cet usage, sinon :class:`ApprovalError` (futur ``print_send``)."""
        status = self.approval_status(version, kind)
        row = self._latest_approval(version, kind)
        if row is None or not status.valid:
            raise ApprovalError(f"validation d'Alexandre nécessaire (état : {status.status})")
        return str(row["token"])

    # --- Réglages en service -------------------------------------------------

    def active_calibration(self) -> str | None:
        """Profil calibré employé pour les nouveaux plateaux, ou ``None``."""
        with self._db() as db:
            row = db.execute("SELECT value FROM state WHERE key = 'calibration'").fetchone()
        return str(json.loads(row["value"])) if row else None

    def use_calibration(self, profile: str | None) -> None:
        with self._db() as db:
            db.execute("DELETE FROM state WHERE key = 'calibration'")
            if profile is not None:
                db.execute("INSERT INTO state VALUES ('calibration', ?)", (json.dumps(profile),))
            self._log(db, "calibration_used", profile=profile)

    # --- Vue courante de la visionneuse ------------------------------------

    def view(self) -> dict[str, Any]:
        with self._db() as db:
            row = db.execute("SELECT value FROM state WHERE key = 'view'").fetchone()
        view: dict[str, Any] = json.loads(row["value"]) if row else {"rev": 0, "kind": "empty"}
        return view

    def set_view(self, kind: str, **fields: Any) -> dict[str, Any]:
        """Change ce que montre la visionneuse ; ``rev`` augmente à chaque appel."""
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT value FROM state WHERE key = 'view'").fetchone()
            rev = (json.loads(row["value"])["rev"] if row else 0) + 1
            view = {"rev": rev, "at": _iso(_now()), "kind": kind, **fields}
            db.execute(
                "INSERT INTO state VALUES ('view', ?) "
                "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                (json.dumps(view, ensure_ascii=False),),
            )
        return view
