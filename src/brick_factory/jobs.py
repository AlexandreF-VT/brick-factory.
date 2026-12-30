"""Travaux lancés dans un autre programme, quand un outil de Claude ne peut pas attendre."""

from __future__ import annotations

import fcntl
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Sequence
from pathlib import Path

from brick_factory.config import REPO_ROOT, Settings


def places(settings: Settings) -> dict[str, str]:
    """Variables d'environnement qui donnent les mêmes dossiers à l'autre programme."""
    found = {
        f"BRICK_FACTORY_{name.upper()}": str(getattr(settings, name))
        for name in ("data_dir", "cache_dir", "projects_dir")
    }
    if settings.ldraw_library is not None:
        found["BRICK_FACTORY_LDRAW_LIBRARY"] = str(settings.ldraw_library)
    for name in ("bambu_studio", "orcaslicer"):
        if (tool := getattr(settings, name)) is not None:
            found[f"BRICK_FACTORY_{name.upper()}"] = str(tool)
    return found


def gently() -> list[str]:
    """À mettre devant une commande lourde : elle prend tout le processeur libre, mais passe
    après l'app et le reste du Mac dès qu'ils en ont besoin."""
    nice = shutil.which("nice")
    return [nice, "-n", "10"] if nice else []


def is_alive(pid: int) -> bool:
    """Le programme tourne encore."""
    try:
        # Un enfant terminé reste visible tant qu'on ne l'a pas relevé.
        if os.waitpid(pid, os.WNOHANG)[0] == pid:
            return False
    except ChildProcessError:
        pass
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


# --- Travaux suivis par un verrou -------------------------------------------------------
#
# Le programme lancé hérite d'un fichier verrouillé, que le système libère quand il s'arrête,
# même brutalement. Pas de numéro de programme à surveiller : après un redémarrage du Mac, un
# ancien numéro peut appartenir à un autre programme.

_CHECKING = threading.Lock()


def launch(arguments: Sequence[str], lock: Path, log: Path, settings: Settings) -> bool:
    """Lance ``bf <arguments>`` à part. ``False`` si ce travail est déjà en cours."""
    lock.parent.mkdir(parents=True, exist_ok=True)
    with _CHECKING, lock.open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        with log.open("wb") as out:
            subprocess.Popen(
                [*gently(), sys.executable, "-m", "brick_factory", *arguments],
                cwd=REPO_ROOT,
                env={**os.environ, **places(settings)},
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=out,
                start_new_session=True,
                pass_fds=(handle.fileno(),),
            )
    return True


def is_locked(lock: Path) -> bool:
    """Le travail lancé avec ce verrou tourne encore."""
    if not lock.is_file():
        return False
    with _CHECKING, lock.open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False


def last_line(log: Path) -> str:
    """Dernière ligne du journal : la cause d'un échec, ou l'avancement."""
    try:
        lines = log.read_text(encoding="utf-8", errors="replace").strip().splitlines()
    except OSError:
        return ""
    return lines[-1].strip() if lines else ""
