"""Routes de rangement et de partage : étiquettes, vitrine, exports, statistiques."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from brick_factory.guide import showcase
from brick_factory.guide.statistics import statistics
from brick_factory.guide.tags import set_tags
from brick_factory.project.store import Store
from brick_factory.sources import exchange
from brick_factory.sources.ldraw_geometry import LDrawLibrary


class Tags(BaseModel):
    tags: list[str] = Field(max_length=100)


class Story(BaseModel):
    text: str = Field(max_length=5000)


def sharing_router(
    store: Store,
    library: Callable[[], LDrawLibrary | None],
    from_viewer: Callable[..., None],
) -> APIRouter:
    router = APIRouter(prefix="/api")
    ours = [Depends(from_viewer)]

    @router.put("/projects/{project}/tags", dependencies=ours)
    def tag(project: str, body: Tags) -> dict[str, list[str]]:
        return {"tags": set_tags(store, project, body.tags)}

    @router.get("/projects/{project}/showcase")
    def card(project: str) -> dict[str, Any]:
        return showcase.describe(store, project, library())

    @router.put("/projects/{project}/story", dependencies=ours)
    def tell(project: str, body: Story) -> dict[str, str]:
        return {"story": showcase.set_story(store, project, body.text)}

    @router.get("/projects/{project}/poster.png")
    def poster(project: str) -> FileResponse:
        path = showcase.poster(store, project, library())
        name = showcase.poster_name(store.version(project))
        return FileResponse(path, filename=name, headers={"Cache-Control": "no-cache"})

    @router.get("/projects/{project}/versions/{number}/exports")
    def exports(project: str, number: int) -> list[dict[str, Any]]:
        return exchange.describe(store, store.version(project, number))

    @router.get("/projects/{project}/versions/{number}/export/{wanted}")
    def export(project: str, number: int, wanted: exchange.Format) -> Response:
        """Fichier téléchargé par le navigateur, dans « Téléchargements »."""
        made = exchange.export(store, store.version(project, number), wanted)
        return Response(
            made.content.encode("utf-8"),
            media_type="application/octet-stream",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(made.name)}"},
        )

    @router.get("/statistics")
    def figures() -> dict[str, Any]:
        return statistics(store)

    return router
