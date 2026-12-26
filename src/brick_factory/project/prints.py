"""Validations d'impression, envois à l'imprimante, historique et stock.

Une validation vaut pour un fichier découpé, une imprimante, une seule impression et 24 h.
Elle est signée avec le code d'Alexandre (:mod:`brick_factory.project.signing`), tapé dans
la visionneuse. :meth:`PrintDesk.send` la contrôle, puis l'imprimante la contrôle encore.
Les refus sont journalisés comme les envois.
"""

from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from brick_factory.errors import ApprovalError, BrickFactoryError
from brick_factory.fabrication.planning import NOT_BRICKS
from brick_factory.printer import get_printer
from brick_factory.printer.base import (
    PrintApproval,
    PrinterAdapter,
    PrinterState,
    PrinterStatus,
    check_approval,
)
from brick_factory.project.hashing import file_sha256
from brick_factory.project.signing import ApprovalKey, WrongCodeError
from brick_factory.project.store import APPROVAL_TTL, Store, _iso, _now

if TYPE_CHECKING:
    from brick_factory.fabrication.planning import FabricationPlan, Plate

MAX_TRIES = 5
LOCK = timedelta(minutes=5)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS print_approvals (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    plate INTEGER NOT NULL,
    content TEXT NOT NULL,
    revoked_at TEXT,
    used_at TEXT
);
CREATE TABLE IF NOT EXISTS prints (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    approval_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    plate INTEGER NOT NULL,
    printer TEXT NOT NULL,
    job TEXT NOT NULL,
    color INTEGER NOT NULL,
    parts TEXT NOT NULL,
    grams REAL NOT NULL,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    result TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS print_facts (
    print_id INTEGER PRIMARY KEY,
    seconds INTEGER NOT NULL,
    tuning TEXT NOT NULL,
    fit_base TEXT NOT NULL,
    fit_level INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS stock (
    kind TEXT NOT NULL,
    part TEXT NOT NULL,
    color INTEGER NOT NULL,
    quantity REAL NOT NULL,
    PRIMARY KEY (kind, part, color)
);
"""


class PrintDesk:
    def __init__(self, store: Store, printer: PrinterAdapter | None = None) -> None:
        self.store = store
        self.printer = printer or get_printer(store.settings)
        self.key = ApprovalKey(store.settings.approval_key_file)
        with store._db() as db:
            db.executescript(_SCHEMA)

    # --- Code -----------------------------------------------------------------

    def create_code(self, code: str) -> None:
        """Premier choix du code. Réservé à Alexandre, dans la visionneuse."""
        self.key.create(code)
        with self.store._db() as db:
            self.store._log(db, "code_created")

    def _failures(self) -> dict[str, Any]:
        with self.store._db() as db:
            row = db.execute("SELECT value FROM state WHERE key = 'code_failures'").fetchone()
        found: dict[str, Any] = json.loads(row["value"]) if row else {"count": 0, "until": ""}
        return found

    def _set_failures(self, count: int) -> None:
        until = _iso(_now() + LOCK) if count >= MAX_TRIES else ""
        with self.store._db() as db:
            db.execute(
                "INSERT INTO state VALUES ('code_failures', ?) "
                "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                (json.dumps({"count": count, "until": until}),),
            )
            if count:
                self.store._log(db, "wrong_code", count=count)

    def _sign(self, code: str, payload: dict[str, Any]) -> str:
        failed = self._failures()
        if failed["until"]:
            if datetime.fromisoformat(failed["until"]) > _now():
                raise ApprovalError("trop d'essais : attendre 5 minutes")
            failed = {"count": 0}
        try:
            signature = self.key.sign(code, payload)
        except WrongCodeError:
            self._set_failures(failed["count"] + 1)
            raise
        if failed["count"]:
            self._set_failures(0)
        return signature

    # --- Validations ----------------------------------------------------------

    def approve(
        self, plan: FabricationPlan, number: int, seen_sha256: str, code: str
    ) -> dict[str, Any]:
        """Valide l'impression d'un plateau. Réservé à Alexandre, dans la visionneuse."""
        plate = plan.plate(number)
        if plate.sliced is None:
            raise ApprovalError("plateau pas encore découpé : rien à valider")
        if seen_sha256 != plate.sliced.sha256 or not self._intact(plate):
            raise ApprovalError("le plateau a changé depuis l'affichage : recharger la page")
        now = _now()
        approval = PrintApproval(
            id=secrets.token_hex(12),
            project=plan.project,
            version=plan.version,
            plate=number,
            sha256=plate.sliced.sha256,
            printer=self.printer.name,
            created_at=_iso(now),
            expires_at=_iso(now + APPROVAL_TTL),
        )
        content = {**approval.payload(), "signature": self._sign(code, approval.payload())}
        with self.store._db() as db:
            self._revoke(db, plan, number)
            db.execute(
                "INSERT INTO print_approvals VALUES (?, ?, ?, ?, ?, NULL, NULL)",
                (approval.id, plan.project, plan.version, number, json.dumps(content)),
            )
            self._log(db, "print_approved", plan, number, printer=self.printer.name)
        return self.approval_status(plan, plate)

    def revoke(self, plan: FabricationPlan, number: int) -> dict[str, Any]:
        with self.store._db() as db:
            if self._revoke(db, plan, number):
                self._log(db, "print_revoked", plan, number)
        return self.approval_status(plan, plan.plate(number))

    @staticmethod
    def _revoke(db: Any, plan: FabricationPlan, number: int) -> int:
        count: int = db.execute(
            "UPDATE print_approvals SET revoked_at = ? WHERE project_id = ? AND version = ? "
            "AND plate = ? AND revoked_at IS NULL AND used_at IS NULL",
            (_iso(_now()), plan.project, plan.version, number),
        ).rowcount
        return count

    def _log(self, db: Any, event: str, plan: FabricationPlan, number: int, **more: Any) -> None:
        self.store._log(db, event, project=plan.project, version=plan.version, plate=number, **more)

    @staticmethod
    def _intact(plate: Plate) -> bool:
        if plate.sliced is None:
            return False
        path = Path(plate.sliced.file)
        return path.is_file() and file_sha256(path) == plate.sliced.sha256

    def _latest(self, plan: FabricationPlan, number: int) -> tuple[PrintApproval, Any] | None:
        with self.store._db() as db:
            row = db.execute(
                "SELECT * FROM print_approvals WHERE project_id = ? AND version = ? "
                "AND plate = ? ORDER BY rowid DESC LIMIT 1",
                (plan.project, plan.version, number),
            ).fetchone()
        if row is None:
            return None
        try:
            return PrintApproval(**json.loads(row["content"])), row
        except (TypeError, ValueError):
            return None

    def approval_status(self, plan: FabricationPlan, plate: Plate) -> dict[str, Any]:
        """État : none, valid, used, revoked, expired, modified ou forged."""
        found = self._latest(plan, plate.number)
        if found is None:
            return {"status": "none", "approved_at": None, "expires_at": None}
        approval, row = found
        if row["used_at"] is not None:
            status = "used"
        elif row["revoked_at"] is not None:
            status = "revoked"
        elif not self.key.verify(approval.payload(), approval.signature):
            status = "forged"
        elif (approval.project, approval.version, approval.plate, approval.printer) != (
            plan.project, plan.version, plate.number, self.printer.name,
        ):  # fmt: skip
            status = "none"
        elif not self._intact(plate) or approval.sha256 != (plate.sliced and plate.sliced.sha256):
            status = "modified"
        elif datetime.fromisoformat(approval.expires_at) <= _now():
            status = "expired"
        else:
            status = "valid"
        return {
            "status": status,
            "approved_at": approval.created_at,
            "expires_at": approval.expires_at,
        }

    def withdraw(self, project: str) -> None:
        """Retire les validations encore utilisables d'un projet supprimé."""
        with self.store._db() as db:
            db.execute(
                "UPDATE print_approvals SET revoked_at = ? "
                "WHERE project_id = ? AND revoked_at IS NULL AND used_at IS NULL",
                (_iso(_now()), project),
            )

    def is_printing(self, project: str) -> bool:
        self.sync()
        with self.store._db() as db:
            row = db.execute(
                "SELECT 1 FROM prints WHERE project_id = ? AND result = 'running' AND printer = ?",
                (project, self.printer.name),
            ).fetchone()
        return row is not None

    # --- Envoi ----------------------------------------------------------------

    def send(self, plan: FabricationPlan, number: int, bed_is_clear: bool) -> dict[str, Any]:
        """Envoie et démarre un plateau validé. Refusé, et noté, dans tous les autres cas."""
        try:
            return self._send(plan, number, bed_is_clear)
        except BrickFactoryError as error:
            with self.store._db() as db:
                self._log(db, "print_refused", plan, number, reason=str(error))
            raise

    def _send(self, plan: FabricationPlan, number: int, bed_is_clear: bool) -> dict[str, Any]:
        plate = plan.plate(number)
        state = self.approval_status(plan, plate)["status"]
        found = self._latest(plan, number)
        if state != "valid" or found is None or plate.sliced is None:
            raise ApprovalError(
                f"impression refusée : {_REFUSALS.get(state, state)}. Seul Alexandre peut "
                "valider, avec son code, dans la visionneuse"
            )
        approval = found[0]
        status = self.sync()
        if status.state is PrinterState.OFFLINE:
            raise BrickFactoryError("imprimante injoignable : " + ", ".join(status.errors))
        if status.state.busy:
            raise BrickFactoryError(f"une impression est déjà en cours ({status.job})")
        if not bed_is_clear:
            raise BrickFactoryError(
                "demander à Alexandre si le plateau est vide et propre, puis rappeler avec "
                "bed_is_clear=true"
            )
        path = Path(plate.sliced.file)
        check_approval(approval, self.key, self.printer.name, path)
        remote = self.printer.upload(path)
        # La validation est consommée avant le départ : deux envois simultanés n'en font qu'un.
        with self.store._db() as db:
            used = db.execute(
                "UPDATE print_approvals SET used_at = ? "
                "WHERE id = ? AND used_at IS NULL AND revoked_at IS NULL",
                (_iso(_now()), approval.id),
            ).rowcount
        if used != 1:
            raise ApprovalError("impression refusée : validation déjà utilisée ou retirée")
        try:
            if status.state is not PrinterState.IDLE:
                self.printer.bed_cleared()
            self.printer.start(remote, approval, plate.sliced.seconds)
        except BrickFactoryError:
            with self.store._db() as db:  # rien n'est parti : la validation reste utilisable
                db.execute("UPDATE print_approvals SET used_at = NULL WHERE id = ?", (approval.id,))
            raise
        with self.store._db() as db:
            row = db.execute(
                "INSERT INTO prints (approval_id, project_id, version, plate, printer, job, "
                "color, parts, grams, started_at, result) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'running')",
                (
                    approval.id, plan.project, plan.version, number, self.printer.name, remote,
                    plate.color_code, _contents(plate), plate.sliced.grams, _iso(_now()),
                ),
            )  # fmt: skip
            db.execute(
                "INSERT INTO print_facts VALUES (?, ?, ?, ?, ?)",
                (
                    row.lastrowid,
                    plate.sliced.seconds,
                    json.dumps(plate.sliced.tuning),
                    plan.fit_base,
                    plan.fit_level,
                ),
            )
            self._log(db, "print_started", plan, number, printer=self.printer.name)
        return {"job": remote, "printer": self.printer.name, "seconds": plate.sliced.seconds}

    def stop(self) -> None:
        self.printer.stop()
        self.sync()

    # --- Suivi et stock ---------------------------------------------------------

    def sync(self) -> PrinterStatus:
        """Lit l'imprimante et range en stock ce qui vient de finir."""
        status = self.printer.status()
        if status.state.busy or status.state is PrinterState.OFFLINE:
            return status
        result = "done" if status.state is PrinterState.FINISHED else "failed"
        with self.store._db() as db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute(
                "SELECT * FROM prints WHERE result = 'running' AND printer = ?",
                (self.printer.name,),
            ).fetchall()
            for row in rows:
                if status.job is not None and row["job"] != status.job:
                    continue
                db.execute(
                    "UPDATE prints SET result = ?, ended_at = ? WHERE id = ?",
                    (result, _iso(_now()), row["id"]),
                )
                self.store._log(db, f"print_{result}", job=row["job"])
                # Une impression simulée ne fabrique rien : le vrai stock n'y touche pas.
                if self.printer.name == "simulated":
                    continue
                share = 1.0 if result == "done" else status.progress
                _add(db, "filament", "", row["color"], -row["grams"] * share)
                if result == "done":
                    for part, count in json.loads(row["parts"]).items():
                        if part.startswith(NOT_BRICKS):
                            continue
                        _add(db, "part", part, row["color"], count)
        return status

    def done(self, plan: FabricationPlan, number: int) -> int:
        """Impressions réussies de ce plateau, avec ces pièces, sur l'imprimante actuelle."""
        plate = plan.plate(number)
        with self.store._db() as db:
            row = db.execute(
                "SELECT COUNT(*) AS n FROM prints WHERE project_id = ? AND version = ? "
                "AND plate = ? AND result = 'done' AND printer = ? AND color = ? AND parts = ?",
                (
                    plan.project,
                    plan.version,
                    number,
                    self.printer.name,
                    plate.color_code,
                    _contents(plate),
                ),
            ).fetchone()
        return int(row["n"])

    def loaded_color(self) -> int | None:
        """Bobine sans doute en place : celle de la dernière impression."""
        with self.store._db() as db:
            row = db.execute(
                "SELECT color FROM prints WHERE printer = ? ORDER BY id DESC LIMIT 1",
                (self.printer.name,),
            ).fetchone()
        return int(row["color"]) if row else None

    def history(self, limit: int = 10) -> list[dict[str, Any]]:
        with self.store._db() as db:
            rows = db.execute(
                "SELECT id, project_id AS project, version, plate, printer, started_at, ended_at, "
                "result FROM prints ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]


_REFUSALS = {
    "none": "aucune validation pour ce plateau",
    "used": "la validation a déjà servi pour une impression",
    "revoked": "la validation a été retirée",
    "expired": "la validation a expiré",
    "modified": "le plateau a changé depuis la validation",
    "forged": "la validation n'est pas signée par le code d'Alexandre",
}


def _contents(plate: Plate) -> str:
    return json.dumps(plate.parts(), sort_keys=True)


def _add(db: Any, kind: str, part: str, color: int, amount: float) -> None:
    db.execute(
        "INSERT INTO stock VALUES (?, ?, ?, MAX(0, ?)) ON CONFLICT (kind, part, color) "
        "DO UPDATE SET quantity = MAX(0, quantity + ?)",
        (kind, part, color, amount, amount),
    )


def _rows(store: Store, kind: str) -> list[Any]:
    with store._db() as db:
        db.executescript(_SCHEMA)
        return db.execute(
            "SELECT part, color, quantity FROM stock WHERE kind = ? AND quantity > 0", (kind,)
        ).fetchall()


def stock_of(store: Store) -> dict[tuple[str, int], int]:
    """Pièces imprimées en stock, par numéro LDraw et code couleur."""
    return {(r["part"], r["color"]): int(r["quantity"]) for r in _rows(store, "part")}


def filament_stock(store: Store) -> dict[int, float]:
    """Grammes de filament par code couleur."""
    return {r["color"]: float(r["quantity"]) for r in _rows(store, "filament")}


def set_stock(store: Store, kind: str, part: str, color: int, quantity: float) -> None:
    """Fixe une quantité comptée à la main (pièces ou grammes)."""
    if quantity < 0:
        raise BrickFactoryError("une quantité ne peut pas être négative")
    with store._db() as db:
        db.executescript(_SCHEMA)
        db.execute(
            "INSERT INTO stock VALUES (?, ?, ?, ?) "
            "ON CONFLICT (kind, part, color) DO UPDATE SET quantity = excluded.quantity",
            (kind, part, color, quantity),
        )
        store._log(db, "stock_set", kind=kind, part=part, color=color, quantity=quantity)
