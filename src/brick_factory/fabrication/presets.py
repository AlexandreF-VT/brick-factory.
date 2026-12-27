"""Profils de découpe : ceux de Bambu Studio, mis à plat, plus nos réglages.

Bambu Studio range ses profils en fichiers qui héritent les uns des autres. Sa ligne de
commande ne suit pas ces héritages : on écrit donc trois fichiers complets (machine,
impression, filament) à partir des profils installés avec le logiciel. Ils suivent ainsi
ses mises à jour, et rien n'est recopié dans ce dépôt.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from brick_factory.errors import BrickFactoryError
from brick_factory.fabrication.profiles import NOZZLE, FilamentProfile, PrinterProfile

#: Clés de gestion des profils, sans effet sur la découpe.
_BOOKKEEPING = frozenset({"inherits", "include", "instantiation", "setting_id", "description"})


@dataclass(frozen=True, slots=True)
class PresetLibrary:
    """Dossier ``BBL`` d'un logiciel de découpe."""

    root: Path

    def load(self, kind: str, name: str) -> dict[str, Any]:
        """Profil complet : parents d'abord, puis modèles inclus, puis ses propres valeurs."""
        return {k: v for k, v in self._flat(kind, name, ()).items() if k not in _BOOKKEEPING}

    def has(self, kind: str, name: str) -> bool:
        return self._path(kind, name) is not None

    def _path(self, kind: str, name: str) -> Path | None:
        direct = self.root / kind / f"{name}.json"
        if direct.is_file():
            return direct
        return next((p for p in (self.root / kind).rglob("*.json") if p.stem == name), None)

    def _flat(self, kind: str, name: str, parents: tuple[str, ...]) -> dict[str, Any]:
        path = self._path(kind, name)
        if path is None:
            raise BrickFactoryError(f"profil de découpe introuvable : {name} ({self.root})")
        if name in parents:
            raise BrickFactoryError(f"profil de découpe en boucle : {name}")
        try:
            own: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise BrickFactoryError(f"profil de découpe illisible : {path}") from error
        result: dict[str, Any] = {}
        for source in (own.get("inherits"), *own.get("include", [])):
            if source:
                result.update(self._flat(kind, source, (*parents, name)))
        result.update(own)
        return result


def library_folders(program: Path) -> list[Path]:
    """Où chercher les profils d'un logiciel de découpe, le plus sûr d'abord."""
    real = program.resolve()
    base = real.parent.parent
    folders = [
        base / "Resources" / "profiles",  # application macOS
        real.parent / "resources" / "profiles",
        base / "resources" / "profiles",
        base / "share" / "BambuStudio" / "profiles",
        base / "share" / "OrcaSlicer" / "profiles",
    ]
    # Profils mis à jour en ligne par le logiciel lui-même.
    support = Path.home() / "Library" / "Application Support"
    name = "OrcaSlicer" if "orca" in program.name.lower() else "BambuStudio"
    folders.append(support / name / "system")
    return [folder / "BBL" for folder in folders]


def find_library(program: Path, machine: str) -> PresetLibrary:
    """Profils installés avec ``program`` qui connaissent cette machine."""
    known = [PresetLibrary(f) for f in library_folders(program) if f.is_dir()]
    for library in known:
        if library.has("machine", machine):
            return library
    if known:
        raise BrickFactoryError(
            f"{program.name} ne connaît pas encore « {machine} » : mettre le logiciel à jour"
        )
    raise BrickFactoryError(f"profils de découpe introuvables à côté de {program}")


def process_name(printer: PrinterProfile, layer_height: float, nozzle: float = NOZZLE) -> str:
    choices = printer.slicing(nozzle).process
    name = choices.get(f"{layer_height:.2f}")
    if name is None:
        raise BrickFactoryError(
            f"hauteur de couche {layer_height:g} mm non prévue avec la buse de {nozzle:g} mm "
            f"({', '.join(sorted(choices))})"
        )
    return name


def write_presets(
    library: PresetLibrary,
    printer: PrinterProfile,
    filament: FilamentProfile,
    layer_height: float,
    supports: bool,
    folder: Path,
    infill: int | None = None,
    process_changes: Mapping[str, str | int | float] | None = None,
    filament_changes: Mapping[str, str | int | float] | None = None,
    nozzle: float = NOZZLE,
) -> tuple[Path, Path, Path]:
    """Écrit les trois fichiers à donner au logiciel : machine, impression, filament."""
    machine_name = printer.slicing(nozzle).machine
    process = process_name(printer, layer_height, nozzle)
    chosen = filament.slicing(nozzle)
    changes = {
        **chosen.process,
        **(process_changes or {}),
        "enable_support": int(supports),
    }
    if process_changes and "wall_loops" in process_changes:
        # Compté pour la buse de 0,4 mm : même épaisseur avec des traits plus fins.
        changes["wall_loops"] = round(float(process_changes["wall_loops"]) * NOZZLE / nozzle)
    if infill is not None:
        changes["sparse_infill_density"] = f"{infill}%"
    if supports:
        changes["support_type"] = "tree(auto)"
    material = {**chosen.filament, **(filament_changes or {})}
    wanted: tuple[tuple[str, str, dict[str, str | int | float]], ...] = (
        ("machine", machine_name, {}),
        ("process", process, changes),
        ("filament", chosen.preset, material),
    )
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for kind, name, override in wanted:
        preset = library.load(kind, name)
        for key, value in override.items():
            # Un réglage par buse garde sa forme de liste.
            old = preset.get(key)
            preset[key] = [str(value)] * len(old) if isinstance(old, list) else str(value)
        preset |= {"type": kind, "name": name, "from": "system"}
        if kind != "machine":
            preset["compatible_printers"] = [machine_name]
        path = folder / f"{kind}.json"
        path.write_text(json.dumps(preset, ensure_ascii=False, indent=1), encoding="utf-8")
        paths.append(path)
    return paths[0], paths[1], paths[2]
