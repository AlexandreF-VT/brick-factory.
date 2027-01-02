"""Application FastAPI locale (http://127.0.0.1:8765) : données de la visionneuse.

Elle sert la page compilée (``viewer/dist``), les modèles au format LDraw, la vue
choisie par Claude (flux ``/api/events``) et reçoit les validations d'Alexandre.

Sécurité : l'API n'écoute que sur le Mac, n'accepte que son propre nom d'hôte, et
une validation exige un en-tête qu'une page d'un autre site ne peut pas envoyer. La
validation d'une impression exige en plus le code d'Alexandre, qui la signe.
"""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, SecretStr
from starlette.middleware.trustedhost import TrustedHostMiddleware

from brick_factory import __version__, doctor, shapes
from brick_factory.api import workshop
from brick_factory.api.creation import creation_router
from brick_factory.api.giants import giants_router
from brick_factory.api.guide import guide_router
from brick_factory.api.share import NoticeShare, Shared
from brick_factory.api.sharing import sharing_router
from brick_factory.api.watch import keep_watching
from brick_factory.checks.report import check_version
from brick_factory.config import Settings, get_settings
from brick_factory.engine import mosaic, motion
from brick_factory.errors import ApprovalError, BrickFactoryError, NotFoundError
from brick_factory.fabrication import build as fabrication
from brick_factory.fabrication import shopping
from brick_factory.fabrication.planning import FabricationPlan, Plate
from brick_factory.fabrication.plate_file import read_plate
from brick_factory.fabrication.profiles import load_filament, load_printer
from brick_factory.guide import catalog
from brick_factory.instructions import build as notices
from brick_factory.parts.nominal import NOMINAL
from brick_factory.project import costs
from brick_factory.project.hashing import file_sha256
from brick_factory.project.model import Brick, BrickModel, place
from brick_factory.project.prints import PrintDesk
from brick_factory.project.store import Store, Version
from brick_factory.sources.ldraw_geometry import LDrawLibrary, open_library
from brick_factory.sources.ldraw_pack import pack
from brick_factory.sources.set_import import load_check

EVENT_POLL_S = 0.4
KEEPALIVE_S = 15.0
#: La recherche des notices reprend seule : sets en attente, coupure de réseau.
NOTICE_CHECK_S = 3600.0


class ApprovalRequest(BaseModel):
    digest: str
    """Empreinte affichée à l'écran au moment du clic."""


class CodeRequest(BaseModel):
    code: SecretStr


class PrintApprovalRequest(CodeRequest):
    sha256: str
    """Empreinte du plateau découpé affiché au moment du clic."""


def _require_viewer(x_brick_factory: Annotated[str | None, Header()] = None) -> None:
    if x_brick_factory != "viewer":
        raise HTTPException(403, "action réservée à la visionneuse")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        tasks = [
            asyncio.create_task(keep_searching(settings)),
            asyncio.create_task(keep_watching(settings)),
        ]
        yield
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        share.stop()

    app = FastAPI(title="Brick Factory", version=__version__, lifespan=lifespan)
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", settings.api_host]
    )
    app.state.viewers = 0
    store = Store(settings)
    share = NoticeShare(settings)

    def library() -> LDrawLibrary | None:
        root = doctor.ldraw_root(settings)
        return open_library(root) if root else None

    def packed(ldraw: str) -> dict[str, Any]:
        lib = library()
        result = pack(ldraw, lib, lib.root if lib else None)
        return {"ldraw": result.text, "warnings": result.warnings}

    def describe(model: BrickModel) -> dict[str, Any]:
        return {
            "title": model.title,
            "steps": model.steps,
            "bricks": [b.model_dump() for b in model.bricks],
            "bom": model.bom(),
        }

    @app.exception_handler(BrickFactoryError)
    def known_error(_: Request, error: BrickFactoryError) -> JSONResponse:
        code = 404 if isinstance(error, NotFoundError) else 400
        code = 409 if isinstance(error, ApprovalError) else code
        return JSONResponse({"detail": str(error)}, status_code=code)

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "app": "brick-factory",
            "status": "ok",
            "version": __version__,
            "pid": os.getpid(),
            "viewers": app.state.viewers,
        }

    @app.get("/api/doctor")
    def doctor_report() -> dict[str, Any]:
        return doctor.summary(doctor.run_checks(settings))

    @app.get("/api/nominal")
    def nominal() -> dict[str, float]:
        return NOMINAL.as_dict()

    @app.get("/api/view")
    def view() -> dict[str, Any]:
        return store.view()

    @app.get("/api/events")
    async def events() -> StreamingResponse:
        return StreamingResponse(
            view_events(app, store),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/api/projects")
    def projects() -> list[dict[str, Any]]:
        return [{"id": p.id, "name": p.name, "latest": p.latest} for p in store.projects()]

    @app.get("/api/parts/{part}")
    def part_model(part: str, color: str = "rouge") -> dict[str, Any]:
        lib = library()
        model = place(part, [Brick(part=part, color=color)], lib, lib.root if lib else None)
        model.title = f"{model.bricks[0].name}, {model.bricks[0].color_name}"
        return {**describe(model), **packed(model.to_ldraw(lib))}

    @app.get("/api/projects/{project}/versions/{number}")
    def version_model(project: str, number: int) -> dict[str, Any]:
        version = store.version(project, number)
        model = store.load_model(version)
        check, moving = load_check(store, version), motion.load(store, version)
        return {
            **describe(model),
            **packed(store.load_ldraw(version)),
            "project": version.project_id,
            "version": version.number,
            "versions": [v.number for v in store.versions(version.project_id)],
            "note": version.note,
            "digest": version.digest,
            "inventory": check.model_dump() if check else None,
            "motion": moving.model_dump() if moving else None,
            "flat": mosaic.is_mosaic(store, version),
            "shape": shapes.describe(store, version) if shapes.is_shape(store, version) else None,
            "approval": approval_dict(version.project_id, version.number),
        }

    @app.get("/api/projects/{project}/versions/{number}/shape")
    def version_shape(project: str, number: int) -> dict[str, Any]:
        """Surface d'une forme lisse, à tourner en 3D."""
        return shapes.drawing(store, shapes.find(store, project, number))

    @app.get("/api/projects/{project}/versions/{number}/check")
    def version_check(project: str, number: int) -> dict[str, Any]:
        """Contrôle à part : il peut prendre quelques secondes, le modèle s'affiche avant."""
        return check_version(store, store.version(project, number), library()).model_dump()

    @app.get("/api/projects/{project}/versions/{number}/instructions")
    def version_instructions(project: str, number: int) -> dict[str, Any]:
        """Étapes de la notice, à monter en 3D, et sachets."""
        return notices.describe(store, store.version(project, number))

    def notice_pdf(version: Version) -> Path:
        notice = notices.load(store, version)
        if notice is None:
            raise NotFoundError("pas encore de notice pour cette version")
        return Path(notice.pdf)

    @app.get("/api/projects/{project}/versions/{number}/instructions.pdf")
    def version_pdf(project: str, number: int) -> FileResponse:
        path = notice_pdf(store.version(project, number))
        return FileResponse(
            path,
            media_type="application/pdf",
            filename=path.name,
            content_disposition_type="inline",
            headers={"Cache-Control": "no-cache"},
        )

    # --- Notice sur l'iPhone ou l'iPad --------------------------------------------

    @app.get("/api/share")
    def share_status() -> dict[str, Any]:
        return share.status()

    @app.post(
        "/api/projects/{project}/versions/{number}/share",
        dependencies=[Depends(_require_viewer)],
    )
    def share_notice(project: str, number: int) -> dict[str, Any]:
        """Ouvre un lien, sur le réseau de la maison, vers cette notice et rien d'autre."""
        version = store.version(project, number)
        notice_pdf(version)  # refuse tout de suite s'il n'y a pas de notice

        def data() -> dict[str, Any]:
            model = store.load_model(version)
            return {
                **notices.describe(store, version),
                **packed(store.load_ldraw(version)),
                "title": model.title,
                "project": version.project_id,
                "version": version.number,
                "bricks": [b.model_dump() for b in model.bricks],
                "pdf": "notice.pdf",
            }

        return share.start(
            Shared(version.project_id, version.number, data, lambda: notice_pdf(version))
        )

    @app.delete("/api/share", dependencies=[Depends(_require_viewer)])
    def stop_sharing() -> dict[str, Any]:
        return share.stop()

    def approval_dict(project: str, number: int) -> dict[str, Any]:
        status = store.approval_status(store.version(project, number))
        return {
            "status": status.status,
            "approved_at": status.approved_at,
            "expires_at": status.expires_at,
        }

    @app.post(
        "/api/projects/{project}/versions/{number}/approval",
        dependencies=[Depends(_require_viewer)],
    )
    def approve(project: str, number: int, body: ApprovalRequest) -> dict[str, Any]:
        store.approve(store.version(project, number), body.digest)
        return approval_dict(project, number)

    @app.delete(
        "/api/projects/{project}/versions/{number}/approval",
        dependencies=[Depends(_require_viewer)],
    )
    def revoke(project: str, number: int) -> dict[str, Any]:
        store.revoke(store.version(project, number))
        return approval_dict(project, number)

    # --- Fabrication -----------------------------------------------------------

    def desk() -> PrintDesk:
        return PrintDesk(store)

    def plate_dict(plan: FabricationPlan, plate: Plate, office: PrintDesk) -> dict[str, Any]:
        density = load_filament(plan.options.filament).density_g_cm3
        kinds: dict[tuple[str, str], int] = {}
        for item in plate.items:
            kinds[item.part, item.name] = kinds.get((item.part, item.name), 0) + 1
        return {
            "number": plate.number,
            "color": plate.color_name,
            "color_value": plate.color_value,
            "pieces": len(plate.items),
            "spares": sum(i.spare for i in plate.items),
            "supports": plate.supports,
            "parts": [
                {"part": part, "name": name, "count": count}
                for (part, name), count in sorted(kinds.items(), key=lambda k: (-k[1], k[0]))
            ],
            "grams": fabrication.grams(plate, density),
            "seconds": plate.sliced.seconds if plate.sliced else None,
            "slicer": plate.sliced.slicer if plate.sliced else None,
            "sha256": plate.sliced.sha256 if plate.sliced else None,
            "warnings": plate.sliced.warnings if plate.sliced else [],
            "error": plate.error,
            "done": office.done(plan, plate.number),
            "approval": office.approval_status(plan, plate),
        }

    @app.get("/api/projects/{project}/versions/{number}/plates")
    def plates(project: str, number: int) -> dict[str, Any]:
        """Plateaux d'impression, ou une liste vide s'ils ne sont pas préparés."""
        version = store.version(project, number)
        plan, office = fabrication.load(store, version), desk()
        if plan is None:
            return {"plates": []}
        bed = load_printer(plan.options.printer).build_volume_mm
        return {
            "plates": [plate_dict(plan, p, office) for p in plan.plates],
            "cost": costs.for_plan(store, plan),
            "shopping": shopping.for_plan(store, plan),
            "skipped": [s.model_dump() for s in plan.skipped],
            "warnings": plan.warnings,
            "layer_height": plan.options.layer_height,
            "nozzle": plan.options.nozzle,
            "from_stock": plan.from_stock,
            "bed": [bed.x, bed.y],
            "printer": office.printer.name,
            "code_created_at": office.key.created_at,
        }

    @app.get("/api/projects/{project}/versions/{number}/plates/{plate}")
    def plate_shape(project: str, number: int, plate: int) -> dict[str, Any]:
        """Maillages du plateau, relus dans le fichier donné à la découpe."""
        found = fabrication.require(store, store.version(project, number)).plate(plate)
        path = Path(found.file)
        if not path.is_file() or file_sha256(path) != found.sha256:
            raise BrickFactoryError("le fichier du plateau a changé : refaire les plateaux")
        return read_plate(path)

    @app.post(
        "/api/projects/{project}/versions/{number}/plates/{plate}/approval",
        dependencies=[Depends(_require_viewer)],
    )
    def approve_plate(
        project: str, number: int, plate: int, body: PrintApprovalRequest
    ) -> dict[str, Any]:
        plan = fabrication.require(store, store.version(project, number))
        return desk().approve(plan, plate, body.sha256, body.code.get_secret_value())

    @app.delete(
        "/api/projects/{project}/versions/{number}/plates/{plate}/approval",
        dependencies=[Depends(_require_viewer)],
    )
    def revoke_plate(project: str, number: int, plate: int) -> dict[str, Any]:
        plan = fabrication.require(store, store.version(project, number))
        return desk().revoke(plan, plate)

    @app.post("/api/approval-code", dependencies=[Depends(_require_viewer)])
    def create_code(body: CodeRequest) -> dict[str, Any]:
        office = desk()
        office.create_code(body.code.get_secret_value())
        return {"code_created_at": office.key.created_at}

    @app.get("/api/printer")
    def printer() -> dict[str, Any]:
        return asdict(desk().sync())

    app.include_router(workshop.router(store, _require_viewer))
    app.include_router(guide_router(settings, store, library, _require_viewer))
    app.include_router(sharing_router(store, library, _require_viewer))

    def drawn(model: BrickModel) -> dict[str, Any]:
        return {**describe(model), **packed(model.to_ldraw(library()))}

    app.include_router(creation_router(store, library, drawn, _require_viewer))
    app.include_router(giants_router(store, library, _require_viewer))

    if settings.viewer_dist.is_dir():
        app.mount("/", StaticFiles(directory=settings.viewer_dist, html=True), name="viewer")

    return app


async def keep_searching(settings: Settings) -> None:
    """Relance de temps en temps la recherche des notices qui manquent au catalogue."""
    while True:
        with suppress(BrickFactoryError, OSError, sqlite3.Error):  # catalogue pas encore là
            await asyncio.to_thread(catalog.start_search, settings)
        await asyncio.sleep(NOTICE_CHECK_S)


async def view_events(app: FastAPI, store: Store) -> AsyncIterator[str]:
    """Envoie la vue courante, puis chaque changement (Server-Sent Events).

    Le nombre de flux ouverts dit à Claude si un onglet est déjà là.
    """
    app.state.viewers += 1
    try:
        rev, idle = -1, 0.0
        while True:
            view = await asyncio.to_thread(store.view)
            if view["rev"] != rev:
                rev, idle = view["rev"], 0.0
                yield f"data: {json.dumps(view, ensure_ascii=False)}\n\n"
            elif idle >= KEEPALIVE_S:
                idle = 0.0
                yield ": toujours là\n\n"
            await asyncio.sleep(EVENT_POLL_S)
            idle += EVENT_POLL_S
    finally:
        app.state.viewers -= 1
