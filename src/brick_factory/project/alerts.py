"""Alertes sur l'iPhone, par l'app gratuite ntfy : fin d'un plateau, échec, pause.

Rien ne part tant qu'Alexandre n'a pas activé les alertes. Elles passent par le serveur public
ntfy.sh : qui connaît le nom du canal peut les lire. Le nom est donc tiré au hasard, et les
messages ne disent ni le projet, ni qui imprime.
"""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta
from typing import Any

import httpx

from brick_factory.errors import BrickFactoryError
from brick_factory.fabrication import build as fabrication
from brick_factory.parts.colors import palette
from brick_factory.printer.base import PrinterState, PrinterStatus
from brick_factory.project.preferences import read_state, write_state
from brick_factory.project.prints import PrintDesk
from brick_factory.project.store import Store, _iso, _now

SERVER = "https://ntfy.sh"
TOO_OLD = timedelta(hours=12)
_KEY = "alerts"
_LETTERS = "abcdefghjkmnpqrstuvwxyz23456789"  # sans i, l, o, 0, 1 : à recopier à la main
_SCHEMA = """
CREATE TABLE IF NOT EXISTS print_alerts (
    print_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    PRIMARY KEY (print_id, kind)
);
"""


def enable(store: Store) -> None:
    """Crée le canal. Les impressions déjà finies ne sont pas annoncées."""
    if read_state(store, _KEY) is None:
        groups = ["".join(secrets.choice(_LETTERS) for _ in range(4)) for _ in range(5)]
        write_state(store, _KEY, {"topic": "-".join(["briques", *groups]), "since": _iso(_now())})


def disable(store: Store) -> None:
    write_state(store, _KEY, None)


def enabled(store: Store) -> bool:
    return read_state(store, _KEY) is not None


def describe(store: Store) -> dict[str, Any]:
    found = read_state(store, _KEY)
    if found is None:
        return {"enabled": False}
    return {"enabled": True, "topic": found["topic"], "error": found.get("error", "")}


def push(
    store: Store, title: str, message: str, *, urgent: bool = False, client: Any = httpx
) -> None:
    found = read_state(store, _KEY)
    if found is None:
        raise BrickFactoryError("activer d'abord les alertes sur l'iPhone")
    error = ""
    try:
        client.post(
            SERVER,
            json={
                "topic": found["topic"],
                "title": title,
                "message": message,
                "priority": 4 if urgent else 3,
            },
            timeout=10,
        ).raise_for_status()
    except httpx.HTTPError as failure:
        error = "alerte non envoyée : pas de réseau, ou ntfy.sh ne répond pas"
        raise BrickFactoryError(error) from failure
    finally:
        now = read_state(store, _KEY)  # les alertes ont pu être coupées pendant l'envoi
        if now is not None and now["topic"] == found["topic"] and error != now.get("error", ""):
            write_state(store, _KEY, {**now, "error": error})


def test(store: Store, client: Any = httpx) -> None:
    push(store, "Brick Factory", "Les alertes fonctionnent.", client=client)


def deliver(store: Store, desk: PrintDesk, status: PrinterStatus, client: Any = httpx) -> int:
    """Annonce chaque fin, échec ou pause, une seule fois. Un envoi raté est repris ensuite."""
    found = read_state(store, _KEY)
    if found is None:
        return 0
    with store._db() as db:
        db.executescript(_SCHEMA)
        rows = db.execute(
            "SELECT * FROM prints WHERE printer = ? AND (result = 'running' OR ended_at >= ?) "
            "ORDER BY id",
            (desk.printer.name, found["since"]),
        ).fetchall()
    sent = 0
    for row in rows:
        kind = row["result"]
        if kind == "running":
            if status.state is not PrinterState.PAUSED:
                continue
            kind = "paused"
        elif datetime.fromisoformat(row["ended_at"]) < _now() - TOO_OLD:
            continue
        with store._db() as db:
            fresh = db.execute(
                "INSERT OR IGNORE INTO print_alerts VALUES (?, ?)", (row["id"], kind)
            ).rowcount
        if not fresh:
            continue
        title, advice = _TOLD[kind]
        try:
            push(
                store, title, f"{_plate(store, row)}. {advice}", urgent=kind != "done",
                client=client,
            )  # fmt: skip
        except BrickFactoryError:
            with store._db() as db:
                db.execute(
                    "DELETE FROM print_alerts WHERE print_id = ? AND kind = ?", (row["id"], kind)
                )
            raise
        sent += 1
    return sent


_TOLD = {
    "done": ("Plateau terminé", "Retire les pièces avant de lancer la suite."),
    "failed": ("Impression arrêtée", "Le plateau n'est pas fini : va voir l'imprimante."),
    "paused": ("Impression en pause", "L'imprimante t'attend."),
}


def _plate(store: Store, row: Any) -> str:
    text = f"Plateau {row['plate']}"
    try:
        plan = fabrication.load(store, store.version(row["project_id"], row["version"]))
    except BrickFactoryError:
        plan = None
    if plan is not None:
        text += f" sur {len(plan.plates)}"
    if color := palette().get(row["color"]):
        text += f", {color.name}"
    return text + (" (essai simulé)" if row["printer"] == "simulated" else "")
