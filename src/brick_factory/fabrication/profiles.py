"""Lecture des profils machine et filament (fichiers TOML de ``profiles/``)."""

from __future__ import annotations

import tomllib
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from brick_factory.config import get_settings


class BuildVolume(BaseModel):
    x: float
    y: float
    z: float


class PrinterSlicer(BaseModel):
    """Profils du logiciel de découpe à employer pour cette machine."""

    machine: str = ""
    bed_type: str = ""
    process: dict[str, str] = Field(default_factory=dict)
    """Hauteur de couche (« 0.12 ») → nom du profil d'impression."""


class FilamentSlicer(BaseModel):
    """Profil du filament, et réglages à changer dans les profils du logiciel."""

    preset: str = ""
    process: dict[str, str | int | float] = Field(default_factory=dict)
    filament: dict[str, str | int | float] = Field(default_factory=dict)


class PrinterProfile(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str
    name: str
    status: str
    build_volume_mm: BuildVolume
    slicer: PrinterSlicer = Field(default_factory=PrinterSlicer)


class FilamentTemperatures(BaseModel):
    nozzle: float
    bed: float
    chamber: float


class Shrinkage(BaseModel):
    xy_percent: float
    z_percent: float = 0.0


class FilamentProfile(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str
    name: str
    material: str
    status: str
    temperatures_c: FilamentTemperatures
    shrinkage: Shrinkage
    density_g_cm3: float = 1.04
    slicer: FilamentSlicer = Field(default_factory=FilamentSlicer)


def _load(path: Path) -> dict[str, object]:
    with path.open("rb") as handle:
        return tomllib.load(handle)


def _profiles_dir(profiles_dir: Path | None) -> Path:
    return profiles_dir if profiles_dir is not None else get_settings().profiles_dir


def load_printer(profile_id: str, profiles_dir: Path | None = None) -> PrinterProfile:
    path = _profiles_dir(profiles_dir) / "printers" / f"{profile_id}.toml"
    return PrinterProfile.model_validate(_load(path))


def load_filament(profile_id: str, profiles_dir: Path | None = None) -> FilamentProfile:
    path = _profiles_dir(profiles_dir) / "filaments" / f"{profile_id}.toml"
    return FilamentProfile.model_validate(_load(path))


def list_profiles(kind: str, profiles_dir: Path | None = None) -> list[str]:
    """Identifiants des profils d'un type (``printers`` ou ``filaments``)."""
    folder = _profiles_dir(profiles_dir) / kind
    return sorted(p.stem for p in folder.glob("*.toml"))
