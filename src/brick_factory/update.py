"""Mise à jour en une commande (``bf update``) : sauvegarde, code, bibliothèques, visionneuse."""

from __future__ import annotations

import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from brick_factory.config import REPO_ROOT, Settings
from brick_factory.errors import BrickFactoryError
from brick_factory.project import backup

#: Réécrits par npm et par Tauri, pas par Alexandre : remis en place sans rien demander.
REWRITTEN = ("viewer/package-lock.json", "desktop/src-tauri/Cargo.toml")

Runner = Callable[[list[str], Path], None]


def _run(command: list[str], folder: Path) -> None:
    done = subprocess.run(command, cwd=folder, check=False)
    if done.returncode != 0:
        raise BrickFactoryError(f"échec de « {' '.join(command)} » (détails ci-dessus)")


def _program(name: str) -> str:
    local = Path.home() / ".local" / "bin" / name
    found = shutil.which(name) or (str(local) if local.is_file() else None)
    if found is None:
        raise BrickFactoryError(f"{name} est introuvable : relancer ./scripts/setup_mac.sh")
    return found


def modified_files(repo: Path) -> list[str]:
    """Fichiers du dépôt changés à la main."""
    done = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=no"],
        cwd=repo, capture_output=True, text=True, check=False,
    )  # fmt: skip
    if done.returncode != 0:
        raise BrickFactoryError(f"{repo} n'est pas un dépôt Git utilisable : {done.stderr.strip()}")
    return [line[3:] for line in done.stdout.splitlines()]


def update(
    settings: Settings,
    say: Callable[[str], None],
    *,
    repo: Path = REPO_ROOT,
    run: Runner = _run,
) -> None:
    """Met tout à jour. S'arrête à la première erreur ; peut être relancé."""
    uv, npm = _program("uv"), _program("npm")
    changed = modified_files(repo)
    if edited := [name for name in changed if name not in REWRITTEN]:
        raise BrickFactoryError(
            f"des fichiers du dépôt ont été modifiés ({', '.join(edited[:5])}) : "
            "demander à Claude de les ranger, rien n'a été mis à jour"
        )
    if changed:
        run(["git", "checkout", "--", *changed], repo)
    say("Sauvegarde des projets")
    say(f"  {backup.create(settings, auto=True).path}")
    say("Nouveau code")
    run(["git", "pull", "--ff-only"], repo)
    say("Bibliothèques Python")
    run([uv, "sync", "--all-extras"], repo)
    say("Visionneuse")
    run([npm, "ci", "--no-audit", "--no-fund"], repo / "viewer")
    run([npm, "run", "build"], repo / "viewer")
    # Le programme en cours est l'ancien : la suite est faite par le nouveau.
    fresh = [sys.executable, "-m", "brick_factory"]
    if sys.platform == "darwin":
        say("App Mac")
        run([*fresh, "app", "install"], repo)
    run([*fresh, "version"], repo)
    say("Si Claude est ouvert : le quitter complètement (Cmd+Q), puis le rouvrir")
