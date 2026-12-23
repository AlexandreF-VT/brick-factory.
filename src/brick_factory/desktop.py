"""App Mac (Tauri, dossier ``desktop/``) : la construire, l'installer, l'ouvrir.

L'app est une fenêtre autour de la visionneuse. Elle démarre le moteur installé dans ce
dépôt et ne contient aucune copie du code Python : elle n'est donc reconstruite que si
``desktop/`` a changé. Construite sur le Mac et non téléchargée, elle s'ouvre sans
avertissement de macOS.
"""

from __future__ import annotations

import hashlib
import os
import plistlib
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from brick_factory.config import REPO_ROOT, Settings
from brick_factory.errors import BrickFactoryError

APP_TITLE = "Brick Factory"
BUNDLE_ID = "local.brick-factory.app"
SOURCES = REPO_ROOT / "desktop"

_STAMP = "Contents/Resources/sources.sha256"
_BUILT = Path("src-tauri/target/release/bundle/macos") / f"{APP_TITLE}.app"
_GENERATED = frozenset({"node_modules", "target", "gen"})
_RUSTUP = (
    "curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal"
)

Runner = Callable[[list[str], Path, dict[str, str]], None]


def app_folders() -> tuple[Path, ...]:
    """Dossiers possibles : celui du compte, puis celui de tout le Mac."""
    return Path.home() / "Applications", Path("/Applications")


def _writable(folder: Path) -> bool:
    """On peut y écrire, ou le créer. Certains installateurs laissent un dossier verrouillé."""
    while not folder.exists():
        folder = folder.parent
    return folder.is_dir() and os.access(folder, os.W_OK | os.X_OK)


def app_path() -> Path:
    """Là où est l'app, sinon là où l'installer : le premier dossier où l'on peut écrire."""
    places = [folder / f"{APP_TITLE}.app" for folder in app_folders()]
    usable = [app for app in places if _writable(app.parent)]
    ours = [app for app in usable if _is_ours(app)]
    return (ours or usable or places)[0]


def is_installed() -> bool:
    return sys.platform == "darwin" and (app_path() / "Contents" / "Info.plist").is_file()


def sources_digest(sources: Path = SOURCES) -> str:
    """Empreinte du code de l'app et de l'endroit où il est : l'app connaît son dépôt."""
    digest = hashlib.sha256(str(sources.resolve()).encode())
    for path in sorted(sources.rglob("*")):
        name = path.relative_to(sources)
        if path.is_file() and path.name != ".DS_Store" and not _GENERATED & set(name.parts):
            digest.update(f"\n{name.as_posix()}\n".encode() + path.read_bytes())
    return digest.hexdigest()


def is_current(app: Path, sources: Path = SOURCES) -> bool:
    try:
        return (app / _STAMP).read_text(encoding="ascii") == sources_digest(sources)
    except OSError:
        return False


def _is_ours(app: Path) -> bool:
    try:
        info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
    except (OSError, plistlib.InvalidFileException):
        return False
    return bool(info.get("CFBundleIdentifier") == BUNDLE_ID)


def _run(command: list[str], folder: Path, env: dict[str, str]) -> None:
    if subprocess.run(command, cwd=folder, env=env, check=False).returncode != 0:
        raise BrickFactoryError(f"échec de « {' '.join(command)} » (détails ci-dessus)")


def _environment() -> dict[str, str]:
    """Le PATH du Terminal, plus Rust : son installateur n'est lu qu'au prochain Terminal."""
    cargo = Path(os.environ.get("CARGO_HOME", Path.home() / ".cargo")) / "bin"
    return {**os.environ, "PATH": f"{cargo}{os.pathsep}{os.environ.get('PATH', '')}"}


def _check_tools(say: Callable[[str], None], run: Runner) -> dict[str, str]:
    env = _environment()
    if shutil.which("npm", path=env["PATH"]) is None:
        raise BrickFactoryError("Node.js est introuvable : relancer ./scripts/setup_mac.sh")
    if subprocess.run(["/usr/bin/xcode-select", "-p"], capture_output=True, check=False).returncode:
        raise BrickFactoryError(
            "outils de développement Apple absents : lancer « xcode-select --install », "
            "accepter, puis recommencer"
        )
    if shutil.which("cargo", path=env["PATH"]) is None:
        say("Installation de Rust (installateur officiel, dans ~/.cargo et ~/.rustup)")
        run(["/bin/bash", "-o", "pipefail", "-c", _RUSTUP], Path.home(), env)
    return env


def install(
    say: Callable[[str], None], *, force: bool = False, sources: Path = SOURCES, run: Runner = _run
) -> Path:
    """Construit l'app si besoin et la range dans le dossier Applications."""
    if sys.platform != "darwin":
        raise BrickFactoryError("l'app s'installe seulement sur un Mac ; ici : bf serve api")
    app = app_path()
    if not _writable(app.parent):  # le dire avant de compiler, pas après
        folders = " ni dans ".join(map(str, app_folders()))
        raise BrickFactoryError(f"ce compte ne peut pas écrire dans {folders}")
    if app.exists() and not _is_ours(app):
        raise BrickFactoryError(f"{app} existe déjà et n'est pas notre app : la déplacer d'abord")
    if not force and is_current(app, sources):
        say("App déjà à jour")
        return app
    env = _check_tools(say, run)
    say("Construction de l'app (plusieurs minutes la première fois)")
    run(["npm", "ci", "--no-audit", "--no-fund"], sources, env)
    run(["npm", "run", "build"], sources, env)
    try:
        _place(sources / _BUILT, app, sources_digest(sources))
    except OSError as error:
        raise BrickFactoryError(f"app impossible à écrire dans {app.parent} : {error}") from error
    return app


def _place(built: Path, app: Path, digest: str) -> None:
    app.parent.mkdir(parents=True, exist_ok=True)
    draft = app.with_name(f".{app.name}.en-cours")
    shutil.rmtree(draft, ignore_errors=True)
    shutil.copytree(built, draft, symlinks=True)
    (draft / _STAMP).write_text(digest, encoding="ascii")
    if sys.platform == "darwin":  # le repère ajouté change le contenu : signer de nouveau
        signed = subprocess.run(
            ["/usr/bin/codesign", "--force", "--sign", "-", str(draft)],
            capture_output=True, text=True, check=False,
        )  # fmt: skip
        if signed.returncode != 0:
            raise BrickFactoryError(f"signature de l'app impossible : {signed.stderr.strip()}")
    if app.exists():
        shutil.rmtree(app)
    draft.rename(app)


def open_app() -> bool:
    """Ouvre l'app, ou ramène sa fenêtre devant. ``False`` si elle n'est pas installée."""
    if not is_installed():
        return False
    done = subprocess.run(["/usr/bin/open", str(app_path())], capture_output=True, check=False)
    return done.returncode == 0


def engine(settings: Settings) -> dict[str, Any]:
    """Démarre le moteur pour l'app, et lui dit où il est (lu par ``engine.rs``)."""
    from brick_factory.api.launcher import base_url, ensure_running

    running = ensure_running(settings)
    return {
        "url": base_url(settings),
        "version": running["version"],
        "projects_dir": str(settings.projects_dir),
        "backup_dir": str(settings.backup_dir),
    }
