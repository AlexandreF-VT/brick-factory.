"""Routes de l'usage guidé : parcours, bibliothèque, vignettes, dépannage (P9)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from brick_factory.config import Settings
from brick_factory.errors import NotFoundError
from brick_factory.guide import catalog, trash
from brick_factory.guide import help as troubleshooting
from brick_factory.guide import journey as journeys
from brick_factory.guide import library as shelves
from brick_factory.guide.pictures import LARGE, SMALL, picture
from brick_factory.project.store import Store
from brick_factory.sources import manuals, notice_links
from brick_factory.sources.ldraw_geometry import LDrawLibrary

#: Un scan de téléphone ou un modèle Studio reste loin en dessous.
MAX_UPLOAD = 300_000_000


class Answer(BaseModel):
    action: journeys.Action
    size: int | None = Field(None, ge=4, le=100)
    stand_up: bool = False
    size_mm: float | None = Field(None, ge=5, le=1000)
    color: str | None = Field(None, max_length=40)
    layer_height: float | None = None


class Search(BaseModel):
    paused: bool


class Built(BaseModel):
    built: bool


def guide_router(
    settings: Settings,
    store: Store,
    library: Callable[[], LDrawLibrary | None],
    from_viewer: Callable[..., None],
) -> APIRouter:
    """``from_viewer`` : refuse une action qui ne vient pas de notre page."""
    router = APIRouter(prefix="/api")
    ours = [Depends(from_viewer)]

    def described(journey: journeys.Journey) -> dict[str, Any]:
        return journeys.describe(settings, journey)

    # --- Parcours ---------------------------------------------------------------------

    @router.get("/journeys")
    def all_journeys() -> list[dict[str, Any]]:
        gone = {p.id for p in store.trashed()}
        return [described(j) for j in journeys.listing(settings) if j.owner not in gone]

    @router.post("/journeys", dependencies=ours)
    def create(
        source: Annotated[journeys.Source, Form()],
        title: Annotated[str, Form(max_length=80)],
        text: Annotated[str, Form(max_length=4000)] = "",
        size: Annotated[int, Form(ge=4, le=100)] = 24,
        goal: Annotated[journeys.Goal, Form()] = "bricks",
        size_mm: Annotated[float | None, Form(ge=5, le=1000)] = None,
        color: Annotated[str | None, Form(max_length=40)] = None,
        layer_height: Annotated[float | None, Form()] = None,
        files: Annotated[list[UploadFile] | None, File()] = None,
    ) -> dict[str, Any]:
        given = files or []
        if sum(f.size or 0 for f in given) > MAX_UPLOAD:
            raise HTTPException(413, "fichiers trop lourds (300 Mo au plus)")
        contents = [(f.filename or "fichier", f.file.read()) for f in given]
        made = journeys.create(
            settings,
            source,
            title,
            text=text,
            size=size,
            files=contents,
            goal=goal,
            size_mm=size_mm,
            color=color,
            layer_height=layer_height,
        )
        return described(made)

    @router.get("/journeys/{journey}")
    def one(journey: str) -> dict[str, Any]:
        return described(journeys.load(settings, journey))

    @router.post("/journeys/{journey}", dependencies=ours)
    def answer(journey: str, body: Answer) -> dict[str, Any]:
        found = journeys.advance(
            settings,
            journey,
            body.action,
            size=body.size,
            stand_up=body.stand_up,
            size_mm=body.size_mm,
            color=body.color,
            layer_height=body.layer_height,
        )
        return described(found)

    @router.delete("/journeys/{journey}", dependencies=ours)
    def forget(journey: str) -> dict[str, bool]:
        journeys.forget(settings, journey)
        return {"removed": True}

    @router.get("/journeys/{journey}/object.png")
    def preview(journey: str) -> FileResponse:
        path = journeys.object_preview(settings, journey)
        return FileResponse(path, headers={"Cache-Control": "no-cache"})

    @router.get("/sets")
    def sets(q: str) -> dict[str, Any]:
        """Sets dont le numéro ou le nom correspond, dans le catalogue hors ligne."""
        from brick_factory.sources.rebrickable_catalog import Catalog

        found = Catalog().search(q, limit=8)
        return {
            "total": found.total,
            "sets": [
                {"number": s.number, "name": s.name, "year": s.year, "parts": s.parts}
                for s in found.sets
            ],
        }

    # --- Catalogue de tous les sets ------------------------------------------------------

    @router.get("/catalog")
    def all_sets(
        q: str = "",
        theme: str = "",
        decade: int | None = None,
        notice: notice_links.State | None = None,
        everything: bool = False,
        sort: catalog.Sort = "recent",
        offset: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=200)] = 60,
    ) -> dict[str, Any]:
        query = catalog.Query(q, theme, decade, notice, everything, sort)
        return catalog.browse(settings, query, offset, limit)

    @router.get("/catalog-overview")
    def overview() -> dict[str, Any]:
        return catalog.overview(settings)

    @router.post("/catalog-search", dependencies=ours)
    def search_all(body: Search) -> dict[str, Any]:
        """Lance ou met en pause la recherche des notices de tout le catalogue."""
        notice_links.set_paused(settings, body.paused)
        catalog.start_search(settings)
        return catalog.progress(settings)

    @router.get("/catalog/{number}")
    def one_set(number: str) -> dict[str, Any]:
        return catalog.entry(settings, catalog.one(settings, number))

    @router.get("/catalog/{number}/picture")
    def set_picture(number: str, size: catalog.Size = "small") -> FileResponse:
        path = catalog.picture(settings, number, size)
        return FileResponse(path, headers={"Cache-Control": "max-age=604800"})

    @router.post("/catalog/{number}/search", dependencies=ours)
    def search_one(number: str) -> dict[str, Any]:
        return catalog.search_now(settings, number)

    @router.post("/catalog/{number}/download", dependencies=ours)
    def download(number: str) -> dict[str, Any]:
        info = catalog.one(settings, number)
        manuals.start(settings, info.number)
        return catalog.entry(settings, info)

    # --- Bibliothèque --------------------------------------------------------------------

    @router.get("/library")
    def shelf() -> list[dict[str, Any]]:
        return shelves.shelf(store)

    @router.post("/projects/{project}/built", dependencies=ours)
    def built(project: str, body: Built) -> dict[str, bool]:
        shelves.set_built(store, project, body.built)
        return {"built": body.built}

    @router.delete("/projects/{project}", dependencies=ours)
    def discard(project: str) -> dict[str, str]:
        """Met à la corbeille ; rien n'est effacé."""
        found = trash.discard(store, project)
        return {"id": found.id, "name": found.name}

    @router.get("/trash")
    def trashed() -> list[dict[str, Any]]:
        return trash.listing(store)

    @router.post("/trash/{project}/restore", dependencies=ours)
    def restore(project: str) -> dict[str, str]:
        return {"id": store.restore(project).id}

    @router.delete("/trash/{project}", dependencies=ours)
    def erase(project: str) -> dict[str, int]:
        trash.erase(store, project)
        return {"erased": 1}

    @router.delete("/trash", dependencies=ours)
    def empty_trash() -> dict[str, int]:
        return {"erased": trash.empty(store)}

    @router.get("/projects/{project}/versions/{number}/picture.png")
    def thumbnail(project: str, number: int, large: bool = False) -> FileResponse:
        size = LARGE if large else SMALL
        path = picture(store, store.version(project, number), library(), size)
        return FileResponse(path, headers={"Cache-Control": "no-cache"})

    @router.get("/manuals/{number}/{booklet}")
    def manual(number: str, booklet: int) -> FileResponse:
        """Livret d'origine déjà téléchargé sur le Mac."""
        found = manuals.saved(settings, number)
        paths: list[Path] = manuals.files(settings, found) if found else []
        if not 1 <= booklet <= len(paths) or not paths[booklet - 1].is_file():
            raise NotFoundError("livret introuvable")
        path = paths[booklet - 1]
        return FileResponse(
            path,
            media_type="application/pdf",
            filename=path.name,
            content_disposition_type="inline",
        )

    # --- Dépannage --------------------------------------------------------------------------

    @router.get("/help")
    def help_page() -> dict[str, Any]:
        return troubleshooting.report(settings)

    @router.post("/help/{repair}", dependencies=ours)
    def repair(repair: str) -> dict[str, Any]:
        troubleshooting.repair(settings, repair)
        return troubleshooting.report(settings)

    return router
