"""Diagnostic de l'installation : bibliothèques Python, données et programmes externes.

``bf doctor`` affiche ce tableau. Le serveur MCP l'expose aussi, pour que Claude
sache ce qui est disponible sur le Mac avant de lancer une action.
"""

from __future__ import annotations

import importlib.util
import platform
import sys
from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path

from brick_factory import __version__, desktop
from brick_factory.config import Settings, find_tool, get_settings


class Status(StrEnum):
    OK = "ok"
    MISSING = "absent"
    OPTIONAL = "optionnel"


@dataclass(frozen=True, slots=True)
class Check:
    name: str
    category: str
    status: Status
    detail: str
    needed_for: str

    def as_dict(self) -> dict[str, str]:
        data = asdict(self)
        data["status"] = self.status.value
        return data


#: Bibliothèques Python : (module importé, extra pip, usage).
PYTHON_LIBS: tuple[tuple[str, str, str], ...] = (
    ("mcp", "base", "P2 serveur MCP"),
    ("fastapi", "base", "P2 API de la visionneuse"),
    ("cadquery", "cad", "P1 pièces paramétriques"),
    ("trimesh", "cad", "P1/P4 maillages"),
    ("manifold3d", "cad", "P1/P4 booléens robustes"),
    ("ldraw", "ldraw", "P3/P5 fichiers LDraw (pyldraw3)"),
    ("rebrickable", "ldraw", "P3 catalogue Rebrickable"),
    ("gradio_client", "photo", "P7 photos → 3D"),
)

#: Programmes externes : (clé de réglage, nom affiché, usage).
EXTERNAL_TOOLS: tuple[tuple[str, str, str], ...] = (
    ("bambu_studio", "Bambu Studio", "P6 slicing (CLI)"),
    ("orcaslicer", "OrcaSlicer", "P6 slicer de secours"),
    ("lpub3d", "LPub3D", "ouvrir nos fichiers LDraw à étapes"),
    ("leocad", "LeoCAD", "ouvrir nos fichiers LDraw"),
    ("ldview", "LDView", "P1 conversion LDraw → STL de secours"),
    ("blender", "Blender", "retoucher un objet 3D à la main"),
)


def _check_python_lib(module: str, extra: str, needed_for: str) -> Check:
    found = importlib.util.find_spec(module) is not None
    if found:
        return Check(module, "python", Status.OK, "installé", needed_for)
    hint = "uv sync" if extra == "base" else f"uv sync --extra {extra}"
    return Check(module, "python", Status.MISSING, f"à installer : {hint}", needed_for)


def _ldraw_library_path(settings: Settings) -> Path | None:
    if settings.ldraw_library is not None:
        return settings.ldraw_library
    if importlib.util.find_spec("ldraw") is None:
        return None
    from ldraw.config import Config

    return Path(Config.load().ldraw_library_path)


def find_ldraw_root(path: Path | None) -> Path | None:
    """Dossier LDraw qui contient ``parts/`` et ``p/``.

    pyldraw3 décompresse ``complete.zip`` dans ``<chemin configuré>/ldraw/`` :
    on accepte donc le dossier lui-même ou son sous-dossier ``ldraw``.
    """
    if path is None:
        return None
    for candidate in (path, path / "ldraw"):
        if (candidate / "parts").is_dir() and (candidate / "p").is_dir():
            return candidate
    return None


def ldraw_root(settings: Settings | None = None) -> Path | None:
    """Bibliothèque LDraw installée (réglage ``ldraw_library`` ou pyldraw3), ou ``None``."""
    return find_ldraw_root(_ldraw_library_path(settings or get_settings()))


def _check_ldraw_library(settings: Settings) -> Check:
    needed = "P1/P3 géométrie de référence"
    root = find_ldraw_root(_ldraw_library_path(settings))
    if root is not None:
        return Check("Bibliothèque LDraw", "données", Status.OK, str(root), needed)
    return Check(
        "Bibliothèque LDraw",
        "données",
        Status.MISSING,
        "à télécharger : uv run bf setup ldraw",
        needed,
    )


def _check_rebrickable_key(settings: Settings) -> Check:
    needed = "P3 numéros LDraw des pièces (facultatif)"
    if settings.rebrickable_api_key is not None:
        return Check("Clé API Rebrickable", "données", Status.OK, "configurée", needed)
    return Check(
        "Clé API Rebrickable",
        "données",
        Status.MISSING,
        "à ranger dans .env (REBRICKABLE_API_KEY=...)",
        needed,
    )


def _check_photo_token(settings: Settings) -> Check:
    name, needed = "Jeton Hugging Face", "P7 photos → 3D : plus de calcul gratuit par jour"
    if settings.hf_token is not None:
        return Check(name, "données", Status.OK, "configuré", needed)
    return Check(name, "données", Status.OPTIONAL, "à ranger dans .env (HF_TOKEN=...)", needed)


def _check_catalog() -> Check:
    name, needed = "Catalogue Rebrickable", "P3 recherche et inventaire des sets"
    if importlib.util.find_spec("rebrickable") is not None:
        from rebrickable.catalog.database import CatalogPaths
        from rebrickable.config import Config

        paths = CatalogPaths.from_config(Config.load())
        if paths.active_pointer.is_file():
            return Check(name, "données", Status.OK, str(paths.snapshots_dir.parent), needed)
    return Check(name, "données", Status.MISSING, "à télécharger : uv run bf setup catalog", needed)


def _check_viewer(settings: Settings) -> Check:
    needed = "P2 affichage 3D et validation"
    if (settings.viewer_dist / "index.html").is_file():
        return Check("Visionneuse", "données", Status.OK, "compilée", needed)
    hint = "à compiler : cd viewer && npm install && npm run build"
    return Check("Visionneuse", "données", Status.MISSING, hint, needed)


def _check_app() -> Check:
    name, needed = "App Brick Factory", "P8 fenêtre à part, sans navigateur"
    if desktop.is_installed():
        return Check(name, "programme", Status.OK, str(desktop.app_path()), needed)
    hint = "à installer : uv run bf app install"
    return Check(name, "programme", Status.OPTIONAL, hint, needed)


def _check_tool(key: str, label: str, needed_for: str, settings: Settings) -> Check:
    path = find_tool(key, settings)
    if path is not None:
        return Check(label, "programme", Status.OK, str(path), needed_for)
    # La notice a son propre dessin : seule la découpe a besoin d'un autre programme.
    status = Status.MISSING if key == "bambu_studio" else Status.OPTIONAL
    return Check(label, "programme", status, "non trouvé", needed_for)


def run_checks(settings: Settings | None = None) -> list[Check]:
    """Lance tous les contrôles, sans rien installer ni télécharger."""
    settings = settings or get_settings()
    checks = [
        Check(
            "Python",
            "python",
            Status.OK if sys.version_info >= (3, 12) else Status.MISSING,
            platform.python_version(),
            "tout le moteur (3.12+)",
        )
    ]
    checks += [_check_python_lib(*spec) for spec in PYTHON_LIBS]
    checks.append(_check_ldraw_library(settings))
    checks.append(_check_rebrickable_key(settings))
    checks.append(_check_catalog())
    checks.append(_check_photo_token(settings))
    checks.append(_check_viewer(settings))
    checks.append(_check_app())
    checks += [_check_tool(key, label, needed, settings) for key, label, needed in EXTERNAL_TOOLS]
    return checks


def summary(checks: list[Check] | None = None) -> dict[str, object]:
    """Résumé compact (pour Claude) : version, plateforme, éléments manquants."""
    checks = checks if checks is not None else run_checks()
    missing = [c.name for c in checks if c.status is Status.MISSING]
    return {
        "version": __version__,
        "platform": f"{platform.system()} {platform.machine()}",
        "ok": sum(c.status is Status.OK for c in checks),
        "total": len(checks),
        "missing": missing,
        "checks": [c.as_dict() for c in checks],
    }
