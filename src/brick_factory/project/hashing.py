"""Empreintes de fichiers, base du garde-fou d'impression.

Un jeton de validation (P2/P6) sera lié à l'empreinte d'un ensemble de
fichiers : si un seul octet change, l'empreinte change et le jeton devient
invalide. Ce module fournit seulement le calcul, déterministe et testé.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from pathlib import Path

_CHUNK = 1 << 20


def file_sha256(path: Path) -> str:
    """Empreinte SHA-256 (hexadécimale) du contenu d'un fichier."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def manifest(paths: Iterable[Path], root: Path) -> dict[str, str]:
    """Empreinte de chaque fichier, indexée par son chemin relatif à ``root``.

    Les chemins sont écrits avec des ``/`` pour que le manifeste soit identique
    sur macOS et Linux.
    """
    result: dict[str, str] = {}
    for path in paths:
        relative = path.resolve().relative_to(root.resolve()).as_posix()
        result[relative] = file_sha256(path)
    return dict(sorted(result.items()))


def manifest_digest(entries: dict[str, str]) -> str:
    """Empreinte globale d'un manifeste, indépendante de l'ordre des fichiers."""
    digest = hashlib.sha256()
    for relative, file_hash in sorted(entries.items()):
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(file_hash.encode("ascii"))
        digest.update(b"\n")
    return digest.hexdigest()


def directory_digest(root: Path, pattern: str = "**/*") -> str:
    """Empreinte globale de tous les fichiers de ``root`` correspondant à ``pattern``."""
    files = sorted(p for p in root.glob(pattern) if p.is_file())
    return manifest_digest(manifest(files, root))
