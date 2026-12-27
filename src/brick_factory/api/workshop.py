"""Routes de l'atelier : calibration assistée, file d'impression, bobines.

Même protection que le reste de l'API : ce qui change quelque chose exige l'en-tête de la
visionneuse. Lancer un plateau passe par ``PrintDesk.send``, qui refuse tout ce
qu'Alexandre n'a pas validé avec son code.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from brick_factory.calibration import assist
from brick_factory.fabrication import build as fabrication
from brick_factory.parts.colors import palette, resolve_color
from brick_factory.project import alerts, night, preferences, quality
from brick_factory.project import queue as printing
from brick_factory.project.preferences import Preferences
from brick_factory.project.prints import PrintDesk, set_stock
from brick_factory.project.queue import PrintQueue
from brick_factory.project.store import Store


class RunRequest(BaseModel):
    model: str
    color: int | str = "gris clair"
    fine: bool = False


class RatingsRequest(BaseModel):
    ratings: list[assist.Rating]


class ApplyRequest(BaseModel):
    really_printed: bool = False


class QueueRequest(BaseModel):
    project: str
    version: int | None = None
    plates: list[int] = Field(default_factory=list)


class OrderRequest(BaseModel):
    entries: list[int] = Field(default_factory=list)
    by_color: bool = False


class SendRequest(BaseModel):
    bed_is_clear: bool = False


class NightRequest(BaseModel):
    entry: int
    bed_is_clear: bool = False


class FilamentRequest(BaseModel):
    color: int | str
    grams: float = Field(ge=0, le=100_000)
    add: bool = False


def router(store: Store, require_viewer: Callable[..., None]) -> APIRouter:
    api = APIRouter(prefix="/api/workshop")
    guarded = [Depends(require_viewer)]

    # --- Calibration ----------------------------------------------------------

    @api.get("/calibration")
    def calibration() -> dict[str, Any]:
        return assist.summary(store)

    @api.post("/calibration", dependencies=guarded)
    def start(body: RunRequest) -> dict[str, Any]:
        return assist.describe(store, assist.start(store, body.model, body.color, fine=body.fine))

    @api.delete("/calibration/active", dependencies=guarded)
    def unapply() -> dict[str, Any]:
        assist.unapply(store)
        return assist.summary(store)

    @api.get("/calibration/{project}/{number}")
    def run(project: str, number: int) -> dict[str, Any]:
        return assist.describe(store, store.version(project, number))

    @api.post("/calibration/{project}/{number}/ratings", dependencies=guarded)
    def rate(project: str, number: int, body: RatingsRequest) -> dict[str, Any]:
        return assist.rate(store, store.version(project, number), body.ratings)

    @api.post("/calibration/{project}/{number}/apply", dependencies=guarded)
    def apply(project: str, number: int, body: ApplyRequest) -> dict[str, Any]:
        version = store.version(project, number)
        return assist.apply(store, version, really_printed=body.really_printed)

    # --- Imprimante -----------------------------------------------------------

    @api.get("/overview")
    def overview() -> dict[str, Any]:
        return printing.overview(store)

    @api.get("/colors")
    def colors() -> list[dict[str, Any]]:
        return [
            {"code": c.code, "name": c.name, "value": c.value}
            for c in sorted(palette().values(), key=lambda c: c.name)
        ]

    @api.post("/queue", dependencies=guarded)
    def enqueue(body: QueueRequest) -> dict[str, Any]:
        PrintQueue(store).add(body.project, body.version, body.plates)
        return printing.overview(store)

    @api.put("/queue", dependencies=guarded)
    def order(body: OrderRequest) -> dict[str, Any]:
        queue = PrintQueue(store)
        if body.by_color:
            queue.group_by_color()
        else:
            queue.reorder(body.entries)
        return printing.overview(store)

    @api.delete("/queue/{entry}", dependencies=guarded)
    def dequeue(entry: int) -> dict[str, Any]:
        PrintQueue(store).remove([entry])
        return printing.overview(store)

    @api.post("/queue/{entry}/slice", dependencies=guarded)
    def cut(entry: int) -> dict[str, Any]:
        """Découpe le plateau, à part : la page suit l'avancement."""
        queue = PrintQueue(store)
        for line in queue.entries():
            if line["id"] == entry and line["state"] == "unsliced":
                version = store.version(line["project"], line["version"])
                fabrication.start(store, version, slice_plates=[line["plate"]])
        return printing.overview(store)

    @api.post("/queue/{entry}/send", dependencies=guarded)
    def send(entry: int, body: SendRequest) -> dict[str, Any]:
        PrintQueue(store).send(entry, body.bed_is_clear)
        return printing.overview(store)

    @api.post("/stop", dependencies=guarded)
    def stop() -> dict[str, Any]:
        PrintDesk(store).stop()
        return printing.overview(store)

    @api.post("/filament", dependencies=guarded)
    def filament(body: FilamentRequest) -> dict[str, Any]:
        if body.add:
            printing.add_filament(store, body.color, body.grams)
        else:
            set_stock(store, "filament", "", resolve_color(body.color).code, body.grams)
        return printing.overview(store)

    # --- Prix, nuit, alertes, qualité -----------------------------------------

    @api.put("/preferences", dependencies=guarded)
    def prefer(body: Preferences) -> dict[str, Any]:
        preferences.save(store, body)
        return printing.overview(store)

    @api.post("/night", dependencies=guarded)
    def program(body: NightRequest) -> dict[str, Any]:
        """Départ différé d'un plateau déjà validé avec le code."""
        night.schedule(store, body.entry, body.bed_is_clear)
        return printing.overview(store)

    @api.delete("/night", dependencies=guarded)
    def unprogram() -> dict[str, Any]:
        night.cancel(store)
        return printing.overview(store)

    @api.post("/alerts", dependencies=guarded)
    def alert() -> dict[str, Any]:
        alerts.enable(store)
        return printing.overview(store)

    @api.post("/alerts/test", dependencies=guarded)
    def try_alert() -> dict[str, Any]:
        alerts.test(store)
        return printing.overview(store)

    @api.delete("/alerts", dependencies=guarded)
    def silence() -> dict[str, Any]:
        alerts.disable(store)
        return printing.overview(store)

    @api.put("/prints/{print_id}/rating", dependencies=guarded)
    def grade(print_id: int, body: quality.PrintRating) -> dict[str, Any]:
        quality.rate(store, print_id, body)
        return printing.overview(store)

    @api.delete("/prints/{print_id}/rating", dependencies=guarded)
    def ungrade(print_id: int) -> dict[str, Any]:
        quality.rate(store, print_id, None)
        return printing.overview(store)

    @api.delete("/quality", dependencies=guarded)
    def restart_quality() -> dict[str, Any]:
        quality.reset(store)
        return printing.overview(store)

    return api
