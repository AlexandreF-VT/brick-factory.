"""Lecture des fichiers BrickLink Studio (``.io``).

Un ``.io`` est une archive ZIP. On en tire le modèle au format LDraw
(``model.ldr``, couleurs LDraw) et les pièces personnelles du dossier
``CustomParts``, réunis en un seul texte MPD que :mod:`ldraw_model` sait lire.
"""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import PurePosixPath

from brick_factory.errors import BrickFactoryError
from brick_factory.sources.ldraw_text import decode, split_sections

_MODEL = "model.ldr"
_CUSTOM = "customparts/"
#: Mot de passe commun à tous les ``.io`` d'anciennes versions de Studio (documenté par
#: LDraw : https://wiki.ldraw.org/wiki/IO). Ce n'est pas un secret propre à un fichier.
_OLD_FORMAT = b"soho0909"
#: Un fichier plus gros une fois décompressé n'est pas un modèle.
_MAX_SIZE = 200_000_000


def is_studio(data: bytes) -> bool:
    return data.startswith(b"PK")


def studio_to_mpd(data: bytes) -> str:
    """Texte MPD d'un fichier ``.io``. Lève :class:`BrickFactoryError` s'il est illisible."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = {i.filename.replace("\\", "/").lower(): i for i in archive.infolist()}
            if _MODEL not in names:
                raise BrickFactoryError("archive sans modèle : ce n'est pas un fichier Studio .io")
            custom = [
                info
                for name, info in names.items()
                if name.startswith(_CUSTOM) and name.endswith(".dat")
            ]
            if names[_MODEL].file_size + sum(i.file_size for i in custom) > _MAX_SIZE:
                raise BrickFactoryError("fichier Studio trop gros")
            model = decode(archive.read(names[_MODEL], pwd=_OLD_FORMAT))
            parts = {
                _part_name(info.filename): decode(archive.read(info, pwd=_OLD_FORMAT))
                for info in custom
            }
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, ValueError) as error:
        raise BrickFactoryError(
            "fichier Studio illisible : dans Studio, l'exporter en LDraw "
            "(File > Export As), puis importer le .ldr"
        ) from error
    return _join(model, parts)


def _part_name(path: str) -> str:
    """Nom sous lequel le modèle cite la pièce : ``s/x.dat`` pour une sous-pièce."""
    folders = PurePosixPath(path.replace("\\", "/").lower())
    return f"s/{folders.name}" if folders.parent.name == "s" else folders.name


def _join(model: str, parts: dict[str, str]) -> str:
    sections = split_sections(model)
    if not re.search(r"^0\s+FILE\s", model, re.IGNORECASE | re.MULTILINE):
        model = f"0 FILE {_MODEL}\n{model}"
    blocks = [model.rstrip()]
    for name, text in parts.items():
        if name not in sections:
            # Un bloc « 0 FILE » propre au fichier de la pièce couperait le nôtre.
            body = next(iter(split_sections(text).values()))
            blocks.append(f"0 FILE {name}\n{body.strip()}\n0 NOFILE")
    return "\n".join(blocks) + "\n"
