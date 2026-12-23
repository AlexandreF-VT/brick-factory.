"""Des photos à un objet 3D : choix de la photo, appel du service, aperçu, essais gardés.

Chaque essai vit dans ``projects/_photos/<nom>/essai-NNN/`` et n'est jamais écrasé : copies
envoyées, objet 3D, aperçu sous quatre angles, et ``reconstruction.json``.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

from brick_factory.config import REPO_ROOT, Settings
from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.jobs import is_alive, places
from brick_factory.project.store import slugify
from brick_factory.sources import photos as pictures
from brick_factory.sources.reconstruct import Progress, Reconstructor, ServiceError, services

if TYPE_CHECKING:
    import trimesh
    from PIL import Image

MANIFEST = "reconstruction.json"
MODEL = "modele.glb"
PREVIEW = "apercu.png"
_JOB = "travail.pid"
_LOG = "travail.log"
AUTO = "auto"


class Request(BaseModel):
    """Demande de reconstruction."""

    photos: list[Path] = Field(min_length=1, max_length=pictures.MAX_PHOTOS)
    main: int | None = Field(None, ge=1)
    """Numéro de la photo principale ; sinon la plus nette."""
    service: str = AUTO
    crop: pictures.Crop | None = None
    """Zone à garder sur la photo principale."""
    seed: int = Field(0, ge=0, le=2**31 - 1)


class Reconstruction(BaseModel):
    """Objet 3D obtenu à partir de photos."""

    name: str
    attempt: int
    service: str
    photos: list[str]
    """Photos employées, la principale d'abord."""
    seed: int
    created_at: str
    warnings: list[str] = Field(default_factory=list)


def folder(settings: Settings, name: str) -> Path:
    return settings.projects_dir / "_photos" / slugify(name)


def attempts(settings: Settings, name: str) -> list[int]:
    """Essais réussis, du plus ancien au plus récent."""
    found = folder(settings, name).glob(f"essai-*/{MANIFEST}")
    return sorted(int(path.parent.name.removeprefix("essai-")) for path in found)


def attempt_dir(settings: Settings, name: str, attempt: int) -> Path:
    return folder(settings, name) / f"essai-{attempt:03d}"


def load(settings: Settings, name: str, attempt: int | None = None) -> tuple[Reconstruction, Path]:
    """Un essai (le dernier par défaut) et son dossier."""
    known = attempts(settings, name)
    if not known:
        raise NotFoundError(f"pas d'objet reconstruit sous le nom « {name} »")
    number = known[-1] if attempt is None else attempt
    if number not in known:
        raise NotFoundError(f"essai {number} inconnu (essais : {', '.join(map(str, known))})")
    root = attempt_dir(settings, name, number)
    text = (root / MANIFEST).read_text(encoding="utf-8")
    return Reconstruction.model_validate_json(text), root


def plan(
    settings: Settings, request: Request
) -> tuple[list[tuple[Reconstructor, list[Path]]], list[str]]:
    """Services à essayer, avec leurs photos, et remarques sur la photo principale.

    Lève tout de suite ce qui empêcherait le calcul : photo illisible, service inconnu.
    """
    checks, _ = pictures.check_photos(request.photos)
    number = request.main or pictures.best_photo(checks).number
    if number > len(checks):
        raise BrickFactoryError(f"photo {number} : il n'y en a que {len(checks)}")
    check = checks[number - 1]
    notes = [f"photo principale {number} ({check.name}) : {n}" for n in check.notes]
    main = request.photos[number - 1]
    first = [main, *(p for k, p in enumerate(request.photos, start=1) if k != number)]
    known = services(settings)
    if request.service != AUTO:
        if request.service not in known:
            raise BrickFactoryError(
                f"service inconnu : {request.service} (choix : {AUTO}, {', '.join(known)})"
            )
        chosen = known[request.service]
        problem = chosen.missing()
        if problem:
            raise BrickFactoryError(f"{chosen.label} : {problem}")
        # Tripo veut ses vues dans l'ordre face, gauche, dos, droite : ne pas les mélanger.
        used = list(request.photos) if chosen.name == "tripo" and request.main is None else first
        if chosen.max_photos == 1:
            used = [main]
        if len(request.photos) > len(used[: chosen.max_photos]):
            notes.append(f"{chosen.label} : {chosen.max_photos} photo(s) employée(s) au plus")
        return [(chosen, used[: chosen.max_photos])], notes
    tries = []
    for service in known.values():
        if service.missing() is None:
            several = service.name == "trellis"
            tries.append((service, first[: service.max_photos] if several else [main]))
    if not tries:
        reasons = " ; ".join(f"{s.label} : {s.missing()}" for s in known.values())
        raise BrickFactoryError(f"aucun service prêt ({reasons})")
    return tries, notes


def reconstruct(
    settings: Settings, name: str, request: Request, progress: Progress
) -> tuple[Reconstruction, Path]:
    """Reconstruit l'objet, en passant au service suivant si l'un échoue."""
    tries, notes = plan(settings, request)
    root = _new_attempt(settings, name)
    ready: dict[Path, Path] = {}
    failures: list[str] = []
    main = tries[0][1][0]
    for service, used in tries:
        for photo in used:
            if photo not in ready:
                copy = root / f"photo-{len(ready) + 1}.png"
                ready[photo] = pictures.prepare(
                    photo, copy, request.crop if photo == main else None
                )
        partial = root / "brut.glb"
        try:
            service.run([ready[p] for p in used], partial, request.seed, progress)
            progress("contrôle de l'objet reçu")
            shape = _read(partial)
        except ServiceError as error:
            failures.append(str(error))
            progress(str(error))
            continue
        partial.replace(root / MODEL)
        preview(shape).save(root / PREVIEW)
        done = Reconstruction(
            name=slugify(name),
            attempt=int(root.name.removeprefix("essai-")),
            service=service.label,
            photos=[p.name for p in used],
            seed=request.seed,
            created_at=datetime.now(UTC).isoformat(timespec="seconds"),
            warnings=notes + failures,
        )
        text = json.dumps(done.model_dump(), ensure_ascii=False, indent=1)
        (root / MANIFEST).write_text(text, encoding="utf-8")
        return done, root
    raise BrickFactoryError(" ; ".join(failures))


def _new_attempt(settings: Settings, name: str) -> Path:
    base = folder(settings, name)
    base.mkdir(parents=True, exist_ok=True)
    numbers = [int(m[1]) for p in base.iterdir() if (m := re.fullmatch(r"essai-(\d+)", p.name))]
    root = base / f"essai-{max(numbers, default=0) + 1:03d}"
    root.mkdir()
    return root


def _read(path: Path) -> list[trimesh.Trimesh]:
    """Lit l'objet reçu ; un fichier vide ou abîmé compte comme un échec du service."""
    from brick_factory.engine.adjust import drop_dust
    from brick_factory.engine.form import load_mesh

    try:
        return drop_dust(load_mesh(path))[0]
    except BrickFactoryError as error:
        raise ServiceError(f"objet reçu inutilisable : {error}") from error


def preview(meshes: Sequence[trimesh.Trimesh]) -> Image.Image:
    """Aperçu sous quatre angles, pour comparer l'objet aux photos."""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont

    from brick_factory.engine.form import face_colors
    from brick_factory.instructions.render import View, draw_surface

    triangles = np.concatenate([np.asarray(m.triangles, dtype=float) for m in meshes])
    colors = np.concatenate([face_colors(m) for m in meshes]).astype(np.float32)
    size = 400
    sheet = Image.new("RGB", (2 * size, 2 * size), "white")
    draw, font = ImageDraw.Draw(sheet), ImageFont.load_default(20)
    angles = (("face", 0, 8), ("trois quarts", 38, 28), ("profil droit", 270, 8), ("dos", 180, 8))
    for n, (label, azimuth, elevation) in enumerate(angles):
        corner = (n % 2 * size, n // 2 * size)
        view = View(azimuth, elevation)
        sheet.paste(Image.fromarray(draw_surface(triangles, colors, view, size)), corner)
        draw.text((corner[0] + 10, corner[1] + 8), label, fill="#333333", font=font)
    return sheet


# --- Travail en arrière-plan ---------------------------------------------------------------


def start(settings: Settings, name: str, request: Request) -> None:
    """Lance ``bf photo model`` à part : la file d'attente peut durer plusieurs minutes."""
    plan(settings, request)  # refus immédiat, avec la raison
    if is_running(settings, name):
        raise BrickFactoryError(f"« {name} » : une reconstruction est déjà en cours")
    root = folder(settings, name)
    root.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, "-m", "brick_factory", "photo", "model"]
    command += ["--service", request.service, "--seed", str(request.seed)]
    if request.main is not None:
        command += ["--main", str(request.main)]
    if request.crop is not None:
        command += ["--crop", " ".join(map(str, request.crop))]
    command += ["--", name, *(str(p.expanduser().resolve()) for p in request.photos)]
    with (root / _LOG).open("wb") as log:
        process = subprocess.Popen(
            command,
            cwd=REPO_ROOT,
            env={**os.environ, **places(settings)},
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            start_new_session=True,
        )
    (root / _JOB).write_text(str(process.pid), encoding="ascii")


def is_running(settings: Settings, name: str) -> bool:
    try:
        return is_alive(int((folder(settings, name) / _JOB).read_text(encoding="ascii")))
    except (OSError, ValueError):
        return False


def status(settings: Settings, name: str, wait_s: float = 0.0) -> dict[str, Any]:
    """« none », « running », « ready » ou « failed », après ``wait_s`` secondes au plus."""
    deadline = time.monotonic() + wait_s
    while running := is_running(settings, name):
        if time.monotonic() >= deadline:
            break
        time.sleep(0.2)
    log = folder(settings, name) / _LOG
    try:
        lines = log.read_text(encoding="utf-8", errors="replace").strip().splitlines()
        logged = log.stat().st_mtime
    except OSError:
        lines, logged = [], -2.0
    last = lines[-1].strip() if lines else ""
    if running:
        return {"status": "running", "now": last}
    known = attempts(settings, name)
    newest = (attempt_dir(settings, name, known[-1]) / MANIFEST).stat().st_mtime if known else -1.0
    # Un travail réussi finit après avoir écrit son résultat, par la ligne « → fichier ».
    if logged > newest and not last.startswith("→"):
        return {"status": "failed", "error": last or "le calcul s'est arrêté", "attempts": known}
    return {"status": "ready", "attempts": known} if known else {"status": "none"}
