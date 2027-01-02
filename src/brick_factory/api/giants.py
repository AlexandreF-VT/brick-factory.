"""Routes des sets géants : demander, suivre, montrer, mettre une section en briques."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, Response

from brick_factory import giants, shapes
from brick_factory.engine.variants import details
from brick_factory.parts.colors import palette
from brick_factory.project.store import Store
from brick_factory.sources.ldraw_geometry import LDrawLibrary


def giants_router(
    store: Store,
    library: Callable[[], LDrawLibrary | None],
    from_viewer: Callable[..., None],
) -> APIRouter:
    router = APIRouter(prefix="/api")
    ours = [Depends(from_viewer)]

    @router.get("/giants")
    def every() -> list[dict[str, Any]]:
        return giants.listing(store.settings)

    @router.get("/giants-choices")
    def choices() -> dict[str, Any]:
        """Formes que l'on peut agrandir, et couleurs."""
        sources = []
        for project in store.projects():
            if not project.latest:
                continue
            version = store.version(project.id)
            if shapes.is_shape(store, version):
                sources.append({"id": project.id, "name": shapes.name_of(project)})
            elif "source" in details(store, version):
                sources.append({"id": project.id, "name": project.name})
        return {"sources": sources, "colors": sorted({c.name for c in palette().values()})}

    @router.post("/giants", dependencies=ours)
    def create(wish: giants.Wish) -> dict[str, Any]:
        return giants.start(store, wish)

    @router.get("/giants/{name}")
    def one(name: str) -> dict[str, Any]:
        return giants.state(store, name)

    @router.delete("/giants/{name}", dependencies=ours)
    def forget(name: str) -> dict[str, bool]:
        giants.forget(store, name)
        return {"removed": True}

    @router.get("/giants/{name}/view")
    def view(name: str) -> dict[str, Any]:
        return giants.view(store, name)

    @router.get("/giants/{name}/plan.csv")
    def plan(name: str) -> Response:
        return Response(
            giants.plan_csv(store, name),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="plan-de-montage.csv"'},
        )

    @router.post("/giants/{name}/sections/{number}", dependencies=ours)
    def section(name: str, number: int) -> dict[str, Any]:
        version, notes = giants.make_section(store, name, number, library())
        return {"project": version.project_id, "version": version.number, "notes": notes}

    return router
