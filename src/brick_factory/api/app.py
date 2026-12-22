"""Application FastAPI locale (http://127.0.0.1:8765) : données de la visionneuse.

Elle sert la page compilée (``viewer/dist``), les modèles au format LDraw, la vue
choisie par Claude (flux ``/api/events``) et reçoit les validations d'Alexandre.

Sécurité : l'API n'écoute que sur le Mac, n'accepte que son propre nom d'hôte, et
une validation exige un en-tête qu'une page d'un autre site ne peut pas envoyer.
"""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from brick_factory import __version__, doctor
from brick_factory.checks.report import check_version
from brick_factory.config import Settings, get_settings
from brick_factory.errors import ApprovalError, BrickFactoryError, NotFoundError
from brick_factory.instructions import build as notices
from brick_factory.parts.nominal import NOMINAL
from brick_factory.project.model import Brick, BrickModel, place
from brick_factory.project.store import Store
from brick_factory.sources.ldraw_geometry import LDrawLibrary, open_library
from brick_factory.sources.ldraw_pack import pack
from brick_factory.sources.set_import import load_check

EVENT_POLL_S = 0.4
KEEPALIVE_S = 15.0


class ApprovalRequest(BaseModel):
    digest: str
    """Empreinte affichée à l'écran au moment du clic."""


def _require_viewer(x_brick_factory: Annotated[str | None, Header()] = None) -> None:
    if x_brick_factory != "viewer":
        raise HTTPException(403, "action réservée à la visionneuse")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(title="Brick Factory", version=__version__)
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", settings.api_host]
    )
    app.state.viewers = 0
    store = Store(settings)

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
        check = load_check(store, version)
        return {
            **describe(model),
            **packed(store.load_ldraw(version)),
            "project": version.project_id,
            "version": version.number,
            "versions": [v.number for v in store.versions(version.project_id)],
            "note": version.note,
            "digest": version.digest,
            "inventory": check.model_dump() if check else None,
            "approval": approval_dict(version.project_id, version.number),
        }

    @app.get("/api/projects/{project}/versions/{number}/check")
    def version_check(project: str, number: int) -> dict[str, Any]:
        """Contrôle à part : il peut prendre quelques secondes, le modèle s'affiche avant."""
        return check_version(store, store.version(project, number), library()).model_dump()

    @app.get("/api/projects/{project}/versions/{number}/instructions")
    def version_instructions(project: str, number: int) -> dict[str, Any]:
        """Étapes de la notice, à feuilleter en 3D."""
        return notices.describe(store, store.version(project, number))

    @app.get("/api/projects/{project}/versions/{number}/instructions.pdf")
    def version_pdf(project: str, number: int) -> FileResponse:
        version = store.version(project, number)
        notice = notices.load(store, version)
        if notice is None:
            raise NotFoundError("pas encore de notice pour cette version")
        path = Path(notice.pdf)
        return FileResponse(
            path,
            media_type="application/pdf",
            filename=path.name,
            content_disposition_type="inline",
            headers={"Cache-Control": "no-cache"},
        )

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

    if settings.viewer_dist.is_dir():
        app.mount("/", StaticFiles(directory=settings.viewer_dist, html=True), name="viewer")

    return app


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
