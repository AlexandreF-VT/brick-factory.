"""Lecture des profils machine et filament (fichiers TOML de ``profiles/``)."""

from __future__ import annotations

import tomllib
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from brick_factory.config import get_settings
from brick_factory.errors import BrickFactoryError


class BuildVolume(BaseModel):
    x: float
    y: float
    z: float


#: Buses connues, en mm : celle de tous les jours, et la fine pour les minifigs.
NOZZLE = 0.4
FINE_NOZZLE = 0.2


def _for_nozzle[T](name: str, usual: T, fine: T | None, nozzle: float) -> T:
    if nozzle == NOZZLE:
        return usual
    if nozzle == FINE_NOZZLE and fine is not None:
        return fine
    raise BrickFactoryError(f"{name} : pas de réglages pour une buse de {nozzle:g} mm")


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
    slicer_fine: PrinterSlicer | None = None
    """Les mêmes choix avec la buse fine."""

    def slicing(self, nozzle: float = NOZZLE) -> PrinterSlicer:
        return _for_nozzle(self.name, self.slicer, self.slicer_fine, nozzle)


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
    slicer_fine: FilamentSlicer | None = None

    def slicing(self, nozzle: float = NOZZLE) -> FilamentSlicer:
        return _for_nozzle(self.name, self.slicer, self.slicer_fine, nozzle)


def _load(path: Path) -> dict[str, object]:
    return _parse(path, path.stat().st_mtime_ns)


@lru_cache(maxsize=32)
def _parse(path: Path, _changed: int) -> dict[str, object]:
    """Profil lu une fois, et relu dès que son fichier change."""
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
