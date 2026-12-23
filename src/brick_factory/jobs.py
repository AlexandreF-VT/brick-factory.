"""Travaux lancés dans un autre programme, quand un outil de Claude ne peut pas attendre."""

from __future__ import annotations

import os

from brick_factory.config import Settings


def places(settings: Settings) -> dict[str, str]:
    """Variables d'environnement qui donnent les mêmes dossiers à l'autre programme."""
    found = {
        f"BRICK_FACTORY_{name.upper()}": str(getattr(settings, name))
        for name in ("data_dir", "cache_dir", "projects_dir")
    }
    if settings.ldraw_library is not None:
        found["BRICK_FACTORY_LDRAW_LIBRARY"] = str(settings.ldraw_library)
    return found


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
