"""Application FastAPI locale (http://127.0.0.1:8765).

P0 : routes de santé et d'information, et service de la visionneuse compilée
(``viewer/dist``). P2 ajoutera les modèles, la notice et le bouton « Valider ».
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from brick_factory import __version__, doctor
from brick_factory.config import Settings, get_settings
from brick_factory.parts.nominal import NOMINAL


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(title="Brick Factory", version=__version__)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/api/doctor")
    def doctor_report() -> dict[str, Any]:
        return doctor.summary(doctor.run_checks(settings))

    @app.get("/api/nominal")
    def nominal() -> dict[str, float]:
        return NOMINAL.as_dict()

    if settings.viewer_dist.is_dir():
        app.mount("/", StaticFiles(directory=settings.viewer_dist, html=True), name="viewer")

    return app
