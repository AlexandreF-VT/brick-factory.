"""Routes de la création : variantes, couleurs, stock, mouvement, mosaïque, minifigs.

Rien ici n'imprime ni ne valide : chaque demande crée une nouvelle version, l'ancienne reste.
Une photo de mosaïque est lue sur le Mac ; elle ne part nulle part et n'est pas gardée.
"""

from __future__ import annotations

import base64
from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field, ValidationError

from brick_factory import remix
from brick_factory.engine import minifig, mosaic, motion, reuse, variants
from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.parts.colors import palette
from brick_factory.project import palettes
from brick_factory.project.model import BrickModel, place
from brick_factory.project.store import Store
from brick_factory.sources.ldraw_geometry import LDrawLibrary

MAX_PHOTO = 60_000_000


class Recolor(BaseModel):
    palette: str | None = None
    changes: dict[int, int] | None = None
    """Code d'une couleur du modèle vers le code qui la remplace."""


class NewMinifig(BaseModel):
    title: str = Field(min_length=1, max_length=80)
    minifig: minifig.Minifig


def creation_router(
    store: Store,
    library: Callable[[], LDrawLibrary | None],
    drawn: Callable[[BrickModel], dict[str, Any]],
    from_viewer: Callable[..., None],
) -> APIRouter:
    """``drawn`` : modèle prêt à afficher en 3D."""
    router = APIRouter(prefix="/api")
    ours = [Depends(from_viewer)]

    # --- Refaire un modèle autrement -------------------------------------------------------

    @router.get("/projects/{project}/versions/{number}/remix")
    def possible(project: str, number: int, take_apart: bool = False) -> dict[str, Any]:
        """Ce que la page Modèle peut proposer pour cette version."""
        version = store.version(project, number)
        model = store.load_model(version)
        reason, size = "", None
        try:
            size = variants.origin(store, version).options.size
        except BrickFactoryError as error:
            reason = str(error)
        return {
            "refused": reason,
            "size": size,
            "used": palettes.used_colors(model),
            "palettes": palettes.suggestions(model),
            "colors": [
                {"code": c.code, "name": c.name, "value": c.value} for c in palette().values()
            ],
            "stock": reuse.missing(store, version, take_apart),
            "mechanisms": [{"kind": k, "about": motion.ABOUT[k]} for k in motion.KINDS],
            "job": remix.state(store, version.project_id),
        }

    @router.get("/projects/{project}/variants")
    def compared(project: str) -> list[dict[str, Any]]:
        return variants.listing(store, project)

    @router.get("/projects/{project}/remix")
    def progress(project: str) -> dict[str, Any]:
        return remix.state(store, project)

    @router.post("/projects/{project}/remix", dependencies=ours)
    def start(project: str, body: remix.Wish) -> dict[str, Any]:
        return remix.start(store, project, body)

    @router.delete("/projects/{project}/remix", dependencies=ours)
    def forget(project: str) -> dict[str, str]:
        remix.forget(store, project)
        return {"status": "idle"}

    @router.post("/projects/{project}/versions/{number}/recolor", dependencies=ours)
    def recolor(project: str, number: int, body: Recolor) -> dict[str, Any]:
        changes: dict[int | str, int | str] = {o: n for o, n in (body.changes or {}).items()}
        made, done = palettes.recolor_version(
            store, store.version(project, number), library(), palette=body.palette, changes=changes
        )
        return {"version": made.number, "changes": done}

    @router.post("/projects/{project}/versions/{number}/keep", dependencies=ours)
    def keep(project: str, number: int) -> dict[str, Any]:
        return {"version": variants.keep(store, project, number).number}

    # --- Mosaïque ------------------------------------------------------------------------

    def options_of(text: str) -> mosaic.Mosaic:
        try:
            return mosaic.Mosaic.model_validate_json(text)
        except ValidationError as error:
            raise HTTPException(422, "réglages de mosaïque refusés") from error

    def read(photo: UploadFile) -> bytes:
        if (photo.size or 0) > MAX_PHOTO:
            raise HTTPException(413, "photo trop lourde (60 Mo au plus)")
        return photo.file.read()

    def new_name(title: str) -> str:
        """Nom d'un nouveau projet : jamais une version de plus dans un projet sans rapport."""
        try:
            known = store.project(title)
        except NotFoundError:
            return title
        raise BrickFactoryError(f"le projet « {known.name} » existe déjà : choisis un autre nom")

    @router.post("/mosaics/preview", dependencies=ours)
    def mosaic_preview(
        photo: Annotated[UploadFile, File()], options: Annotated[str, Form()]
    ) -> dict[str, Any]:
        grid = mosaic.pixels(mosaic.open_photo(read(photo)), options_of(options))
        picture = base64.b64encode(mosaic.picture(grid)).decode()
        return {**mosaic.facts(grid), "picture": f"data:image/png;base64,{picture}"}

    @router.post("/mosaics", dependencies=ours)
    def mosaic_create(
        photo: Annotated[UploadFile, File()],
        options: Annotated[str, Form()],
        title: Annotated[str, Form(min_length=1, max_length=80)],
    ) -> dict[str, Any]:
        wanted, content = options_of(options), read(photo)
        made, _ = mosaic.create(store, new_name(title), content, wanted, library())
        return {"project": made.project_id, "version": made.number}

    # --- Minifigs ------------------------------------------------------------------------

    @router.get("/minifigs/choices")
    def minifig_choices() -> dict[str, Any]:
        colors = [{"name": c.name, "value": c.value} for c in palette().values()]
        return {
            **minifig.choices(),
            "colors": colors,
            "defaults": minifig.Minifig().model_dump(),
        }

    @router.post("/minifigs/preview", dependencies=ours)
    def minifig_preview(body: minifig.Minifig) -> dict[str, Any]:
        parts = minifig.require_library(library())
        bricks, files = minifig.build(body)
        return drawn(place("Minifig", bricks, parts, parts.root, files))

    @router.post("/minifigs", dependencies=ours)
    def minifig_create(body: NewMinifig) -> dict[str, Any]:
        made = minifig.create(store, new_name(body.title), body.minifig, library())
        return {"project": made.project_id, "version": made.number}

    return router
