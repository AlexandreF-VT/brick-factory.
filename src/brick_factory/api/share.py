"""Suivre une notice sur l'iPhone ou l'iPad, par le réseau de la maison.

L'app complète n'écoute que sur le Mac : elle valide et imprime. Ceci est un second serveur,
sur un autre port, qui ne sait que montrer une notice : aucune action, aucun autre projet. Il
ne démarre qu'à la demande d'Alexandre dans l'app, sur une adresse privée, derrière un lien
tiré au hasard à chaque partage, et s'arrête seul.
"""

from __future__ import annotations

import ipaddress
import secrets
import socket
import threading
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware

from brick_factory.config import Settings
from brick_factory.errors import BrickFactoryError

if TYPE_CHECKING:
    import uvicorn

#: Une journée de montage ; le partage s'arrête ensuite tout seul.
DURATION = timedelta(hours=12)
_STOP_TIMEOUT_S = 5.0


@dataclass(frozen=True, slots=True)
class Shared:
    """Ce que le lien donne à voir."""

    project: str
    version: int
    data: Callable[[], dict[str, Any]]
    pdf: Callable[[], Path]


class NoticeShare:
    """Un seul partage à la fois : en ouvrir un autre ferme le lien précédent."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._lock = threading.Lock()
        self._server: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None
        self._timer: threading.Timer | None = None
        self._status: dict[str, Any] = {"active": False}

    def status(self) -> dict[str, Any]:
        with self._lock:
            return self._status

    def start(self, shared: Shared) -> dict[str, Any]:
        import uvicorn

        if not (self.settings.viewer_dist / "notice.html").is_file():
            raise BrickFactoryError("visionneuse à recompiler : uv run bf update")
        with self._lock:
            self._stop()
            address = lan_address()
            listener = _listen(address, self.settings.share_port)
            token = secrets.token_urlsafe(12)
            app = share_app(token, shared, self.settings.viewer_dist)
            # Sans journal des accès : il contiendrait le lien.
            config = uvicorn.Config(
                app, lifespan="off", access_log=False, log_level="warning",
                timeout_graceful_shutdown=1,
            )  # fmt: skip
            server = uvicorn.Server(config)
            thread = threading.Thread(
                target=server.run, kwargs={"sockets": [listener]}, daemon=True
            )
            thread.start()
            timer = threading.Timer(DURATION.total_seconds(), self.stop)
            timer.daemon = True
            timer.start()
            self._server, self._thread, self._timer = server, thread, timer
            url = f"http://{address}:{self.settings.share_port}/{token}/"
            self._status = {
                "active": True,
                "project": shared.project,
                "version": shared.version,
                "url": url,
                "qr": qr_svg(url),
                "expires_at": (datetime.now(UTC) + DURATION).isoformat(),
            }
            return self._status

    def stop(self) -> dict[str, Any]:
        with self._lock:
            self._stop()
            return self._status

    def _stop(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
        if self._server is not None and self._thread is not None:
            self._server.should_exit = True
            self._thread.join(_STOP_TIMEOUT_S)
        self._server = self._thread = self._timer = None
        self._status = {"active": False}


def share_app(token: str, shared: Shared, dist: Path) -> FastAPI:
    """Le serveur vu par le téléphone : une page, ses données, le PDF. Rien ne s'y écrit."""
    app = FastAPI(title="Notice", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(GZipMiddleware)
    private = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}

    def check(given: str) -> None:
        if not secrets.compare_digest(given.encode(), token.encode()):
            raise HTTPException(404)

    @app.exception_handler(BrickFactoryError)
    def known_error(_: Any, error: BrickFactoryError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=404)

    @app.get("/{given}/")
    def page(given: str) -> FileResponse:
        check(given)
        return FileResponse(dist / "notice.html", headers=private)

    @app.get("/{given}/notice.json")
    def data(given: str) -> JSONResponse:
        check(given)
        return JSONResponse(shared.data(), headers=private)

    @app.get("/{given}/notice.pdf")
    def pdf(given: str) -> FileResponse:
        check(given)
        path = shared.pdf()
        return FileResponse(
            path,
            media_type="application/pdf",
            filename=path.name,
            content_disposition_type="inline",
            headers=private,
        )

    # Programme et polices de la page : publics, comme le dépôt.
    app.mount("/assets", StaticFiles(directory=dist / "assets"))
    return app


def lan_address() -> str:
    """Adresse du Mac sur le réseau de la maison. Aucun paquet n'est envoyé."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))  # adresse réservée aux exemples
            address = str(probe.getsockname()[0])
        except OSError:
            address = "127.0.0.1"
    found = ipaddress.ip_address(address)
    if found.is_loopback:
        raise BrickFactoryError("ce Mac n'est relié à aucun réseau : le connecter au Wi-Fi")
    if not found.is_private:
        raise BrickFactoryError("ce réseau est public : partage refusé, passer par le Wi-Fi maison")
    return address


def _listen(address: str, port: int) -> socket.socket:
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        listener.bind((address, port))
        listener.listen()  # le lien répond dès qu'il est affiché
    except OSError as error:
        with suppress(OSError):
            listener.close()
        raise BrickFactoryError(
            f"le port {port} est pris par un autre programme : "
            "en choisir un autre avec BRICK_FACTORY_SHARE_PORT dans .env"
        ) from error
    return listener


def qr_svg(text: str) -> str:
    """QR code en SVG, avec sa marge blanche : l'appareil photo de l'iPhone l'ouvre."""
    from reportlab.graphics.barcode.qrencoder import QRCode, QRErrorCorrectLevel

    code = QRCode(None, QRErrorCorrectLevel.M)
    code.addData(text)
    code.make()
    size = code.getModuleCount()
    dark = "".join(
        f"M{x + 4} {y + 4}h1v1h-1z" for y in range(size) for x in range(size) if code.isDark(y, x)
    )
    side = size + 8
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {side} {side}" '
        f'shape-rendering="crispEdges"><path fill="#fff" d="M0 0h{side}v{side}H0z"/>'
        f'<path d="{dark}"/></svg>'
    )
