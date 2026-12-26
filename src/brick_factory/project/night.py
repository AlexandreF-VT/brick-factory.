"""Planning de nuit : les longs plateaux pendant le sommeil, les courts en journée.

Entre deux plateaux, quelqu'un doit vider l'imprimante : une nuit = un plateau. Le départ
différé ne remplace aucune étape du verrou. Alexandre valide d'abord le plateau avec son code,
confirme que l'imprimante est vide, puis programme le départ ; à l'heure dite, le moteur
appelle ``PrintDesk.send``, qui refait tous les contrôles. Au moindre doute, il ne lance rien.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, time, timedelta
from typing import Any

from brick_factory.errors import ApprovalError, BrickFactoryError
from brick_factory.fabrication import build as fabrication
from brick_factory.printer.base import PrinterState
from brick_factory.project import preferences
from brick_factory.project.preferences import Preferences, read_state, write_state
from brick_factory.project.prints import PrintDesk
from brick_factory.project.queue import SETUP_S, PrintQueue
from brick_factory.project.store import Store, _iso, _now

GRACE = timedelta(minutes=30)
"""Retard accepté (Mac en veille). Au-delà, le départ est annulé."""
MAX_LINES = 30
_START, _LAST = "night_start", "night_last"


def _next(moment: datetime, at: time) -> datetime:
    """Prochaine fois qu'il sera ``at``, à l'heure du Mac (changement d'heure compris)."""
    day = moment.date()
    while True:
        found = datetime.combine(day, at).astimezone()
        if found > moment:
            return found
        day += timedelta(days=1)


def _asleep(moment: datetime, prefs: Preferences) -> bool:
    return _next(moment, prefs.wake_time) < _next(moment, prefs.bed_time)


def _night_start(ready: datetime, seconds: int, prefs: Preferences) -> datetime:
    """Au coucher, ou plus tôt si le plateau ne finirait pas avant le réveil."""
    bed = _next(ready, prefs.bed_time)
    wake = _next(bed, prefs.wake_time)
    return max(ready, min(bed, wake - timedelta(seconds=seconds)))


def plan(
    entries: Sequence[dict[str, Any]], ready: datetime, prefs: Preferences, color: int | None
) -> list[dict[str, Any]]:
    """Range les plateaux découpés. ``ready`` : quand l'imprimante sera libre.

    Pour chaque nuit, le plus long plateau qui finit avant le réveil. En journée, l'ordre de la
    file, sans changer de bobine tant que possible. Rien n'attend la nuit si tout tient avant.
    ``color`` : bobine en place.
    """
    left = [e for e in entries if e["seconds"] is not None and e["state"] != "printing"]
    result: list[dict[str, Any]] = []
    ready = ready.astimezone()
    while left and len(result) < MAX_LINES:
        if _asleep(ready, prefs):
            ready = _next(ready, prefs.wake_time)
        bed = _next(ready, prefs.bed_time)
        length = (_next(bed, prefs.wake_time) - bed).total_seconds()
        fitting = [e for e in left if e["seconds"] <= length]
        long = max(fitting or left, key=lambda e: e["seconds"])
        day = [
            e
            for e in left
            if e is not long and ready + timedelta(seconds=e["seconds"] + SETUP_S) <= bed
        ]
        if ready + timedelta(seconds=sum(e["seconds"] + SETUP_S for e in left)) <= bed:
            day = left  # tout finit avant le coucher : inutile d'attendre la nuit
        chosen = next((e for e in day if e["color_code"] == color), day[0] if day else long)
        night = not day
        start = _night_start(ready, chosen["seconds"], prefs) if night else ready
        end = start + timedelta(seconds=chosen["seconds"])
        result.append(
            {
                "entry": chosen["id"],
                "name": chosen["name"],
                "plate": chosen["plate"],
                "color": chosen["color"],
                "color_value": chosen["color_value"],
                "change_spool": color is not None and chosen["color_code"] != color,
                "seconds": chosen["seconds"],
                "start": start.isoformat(timespec="minutes"),
                "end": end.isoformat(timespec="minutes"),
                "night": night,
            }
        )
        left = [e for e in left if e is not chosen]
        color = chosen["color_code"]
        ready = end + timedelta(seconds=SETUP_S)
    return result


# --- Départ différé ---------------------------------------------------------------------


def _last_print(store: Store) -> int:
    with store._db() as db:
        return int(db.execute("SELECT COALESCE(MAX(id), 0) AS n FROM prints").fetchone()["n"])


def schedule(store: Store, entry: int, bed_is_clear: bool) -> dict[str, Any]:
    """Programme le départ d'un plateau validé. Réservé à Alexandre, dans l'app."""
    desk = PrintDesk(store)
    queue = PrintQueue(store, desk)
    line = next((e for e in queue.entries() if e["id"] == entry), None)
    if line is None:
        raise BrickFactoryError("ce plateau n'est plus dans la file")
    if line["state"] != "ready":
        raise ApprovalError("départ refusé : valider d'abord ce plateau avec ton code")
    if not bed_is_clear:
        raise BrickFactoryError("confirmer d'abord que le plateau est vide et la bobine en place")
    status = desk.sync()
    if status.state.busy or status.state is PrinterState.OFFLINE:
        raise BrickFactoryError("l'imprimante doit être libre et joignable pour programmer")
    now = _now()
    prefs = preferences.load(store)
    start = _night_start(now.astimezone(), line["seconds"], prefs)
    if _asleep(now.astimezone(), prefs) or start <= now + timedelta(minutes=1):
        raise BrickFactoryError("c'est déjà l'heure : lance l'impression maintenant")
    version = store.version(line["project"], line["version"])
    plate = fabrication.require(store, version)
    found = desk._latest(plate, line["plate"])
    assert found is not None  # l'état « ready » le garantit
    if datetime.fromisoformat(found[0].expires_at) <= start + GRACE:
        raise ApprovalError("la validation expire avant ce départ : valide de nouveau ce plateau")
    write_state(
        store,
        _START,
        {
            "entry": entry,
            "approval": found[0].id,
            "at": _iso(start),
            "after_print": _last_print(store),
        },
    )
    write_state(store, _LAST, None)
    return {"entry": entry, "at": _iso(start)}


def cancel(store: Store) -> None:
    write_state(store, _START, None)


def scheduled(store: Store) -> dict[str, Any] | None:
    found = read_state(store, _START)
    return {"entry": found["entry"], "at": found["at"]} if found else None


def last(store: Store) -> dict[str, Any] | None:
    """Dernier départ de nuit : ``started``, ``message``, ``at``."""
    found: dict[str, Any] | None = read_state(store, _LAST)
    return found


def run_due(store: Store, desk: PrintDesk | None = None) -> dict[str, Any] | None:
    """Lance le plateau programmé si c'est l'heure. Renvoie ce qui s'est passé, ou ``None``."""
    found = read_state(store, _START)
    now = _now()
    if found is None or datetime.fromisoformat(found["at"]) > now:
        return None
    with store._db() as db:  # retiré avant le départ : jamais deux essais
        if db.execute("DELETE FROM state WHERE key = ?", (_START,)).rowcount != 1:
            return None
    try:
        _start(store, desk or PrintDesk(store), found, now)
        result = {"started": True, "message": ""}
    except BrickFactoryError as error:
        result = {"started": False, "message": str(error)}
    write_state(store, _LAST, {**result, "at": _iso(now)})
    return result


def _start(store: Store, desk: PrintDesk, found: dict[str, Any], now: datetime) -> None:
    if now > datetime.fromisoformat(found["at"]) + GRACE:
        raise BrickFactoryError("le Mac était éteint ou en veille à l'heure du départ")
    if _last_print(store) != found["after_print"]:
        raise BrickFactoryError(
            "une autre impression est partie entre-temps : le plateau n'est peut-être plus vide"
        )
    queue = PrintQueue(store, desk)
    line = next((e for e in queue.entries() if e["id"] == found["entry"]), None)
    if line is None:
        raise BrickFactoryError("le plateau a été retiré de la file")
    made = fabrication.require(store, store.version(line["project"], line["version"]))
    approval = desk._latest(made, line["plate"])
    if approval is None or approval[0].id != found["approval"]:
        raise ApprovalError("la validation a changé depuis que le départ a été programmé")
    queue.send(found["entry"], bed_is_clear=True)


def overview(
    store: Store, entries: Sequence[dict[str, Any]], remaining_s: int, color: int | None
) -> dict[str, Any]:
    prefs = preferences.load(store)
    ready = _now() + timedelta(seconds=remaining_s + (SETUP_S if remaining_s else 0))
    return {
        "bed_time": prefs.bed_time.strftime("%H:%M"),
        "wake_time": prefs.wake_time.strftime("%H:%M"),
        "plan": plan(entries, ready, prefs, color),
        "unknown": sum(e["seconds"] is None and e["state"] != "changed" for e in entries),
        "scheduled": scheduled(store),
        "last": last(store),
    }
