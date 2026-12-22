"""Fichiers BrickLink Studio (.io), fabriqués pour l'essai."""

import io
import zipfile
from pathlib import Path

import pytest

from brick_factory.errors import BrickFactoryError
from brick_factory.sources.ldraw_text import split_sections
from brick_factory.sources.studio import is_studio, studio_to_mpd

LINE = "1 4 0 0 0 1 0 0 0 1 0 0 0 1"


def _studio(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, text in files.items():
            archive.writestr(name, text.encode("utf-8-sig"))
    return buffer.getvalue()


def test_model_and_custom_parts() -> None:
    data = _studio(
        {
            "model.ldr": f"0 Camion\r\n{LINE} 3001.dat\r\n{LINE} perso.dat\r\n",
            "model2.ldr": "couleurs BrickLink, à ignorer",
            "CustomParts/parts/Perso.dat": f"0 FILE perso.dat\n0 Perso\n{LINE} s\\bout.dat\n",
            "CustomParts/parts/s/bout.dat": "0 Bout\n",
        }
    )
    assert is_studio(data)
    sections = split_sections(studio_to_mpd(data))
    assert list(sections) == ["model.ldr", "perso.dat", "s/bout.dat"]
    assert "3001.dat" in sections["model.ldr"]
    assert "bout.dat" in sections["perso.dat"]


def test_submodels_are_kept() -> None:
    text = f"0 FILE a.ldr\n{LINE} b.ldr\n0 NOFILE\n0 FILE b.ldr\n{LINE} 3001.dat\n0 NOFILE\n"
    sections = split_sections(studio_to_mpd(_studio({"model.ldr": text})))
    assert list(sections) == ["a.ldr", "b.ldr"]


def test_not_a_studio_file(tmp_path: Path) -> None:
    with pytest.raises(BrickFactoryError, match="sans modèle"):
        studio_to_mpd(_studio({"photo.txt": "x"}))
    with pytest.raises(BrickFactoryError, match="exporter"):
        studio_to_mpd(b"PK\x03\x04 coupe")
