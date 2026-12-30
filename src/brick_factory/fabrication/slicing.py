"""Découpe d'un plateau par Bambu Studio (ou OrcaSlicer), en ligne de commande.

Le logiciel reçoit notre plateau déjà rangé et orienté, et trois profils complets. Il rend
un 3MF qui contient le G-code. La durée, le poids et les avertissements sont lus dedans.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import zipfile
from collections.abc import Sequence
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING
from xml.etree import ElementTree

from brick_factory.config import Settings, find_tool
from brick_factory.errors import BrickFactoryError
from brick_factory.fabrication.planning import Plate, Sliced
from brick_factory.fabrication.presets import PresetLibrary, find_library, write_presets
from brick_factory.fabrication.profiles import NOZZLE, FilamentProfile, PrinterProfile
from brick_factory.jobs import gently
from brick_factory.project.hashing import file_sha256

if TYPE_CHECKING:
    from brick_factory.project.quality import Tuning

TIMEOUT_S = 3600.0
MAX_KEPT = 1_000_000_000
"""Octets de découpes gardées ; au-delà, les plus anciennes sont effacées."""
Report = tuple[int, float, list[str]]
"""Durée (s), poids (g) et avertissements."""
_INFO = "Metadata/slice_info.config"
_TOOLS = (("bambu_studio", "Bambu Studio"), ("orcaslicer", "OrcaSlicer"))

#: Avertissements courants du logiciel, en clair.
_WARNINGS = {
    "bed_temperature_too_high_than_filament": "plateau plus chaud que ne le supporte le filament",
    "not_support_traditional_timelapse": "",
    "not_generate_timelapse": "",
    "smooth_timelapse_without_prime_tower": "",
}


@dataclass(frozen=True, slots=True)
class Slicer:
    name: str
    program: Path
    presets: PresetLibrary


def find_slicer(settings: Settings, machine: str) -> Slicer:
    """Bambu Studio s'il connaît la machine, sinon OrcaSlicer."""
    problems = []
    for tool, name in _TOOLS:
        program = find_tool(tool, settings)
        if program is None:
            continue
        try:
            return Slicer(name, program, find_library(program, machine))
        except BrickFactoryError as error:
            problems.append(str(error))
    raise BrickFactoryError(
        " ; ".join(problems) or "Bambu Studio introuvable : l'installer, puis uv run bf doctor"
    )


def slice_plate(
    slicer: Slicer,
    printer: PrinterProfile,
    filament: FilamentProfile,
    plate: Plate,
    layer_height: float,
    source: Path,
    target: Path,
    infill: int | None = None,
    tuning: Tuning | None = None,
    nozzle: float = NOZZLE,
    cache: Path | None = None,
) -> Sliced:
    """Découpe ``source`` et écrit ``target`` (``.gcode.3mf``).

    ``cache`` : dossier des découpes gardées, pour ne pas refaire deux fois la même.
    """
    with tempfile.TemporaryDirectory(prefix="brick-factory-") as temporary:
        work = Path(temporary)
        machine, process, material = write_presets(
            slicer.presets,
            printer,
            filament,
            layer_height,
            plate.supports,
            work,
            infill,
            tuning.process() if tuning else None,
            tuning.filament() if tuning else None,
            nozzle,
        )
        kept = _kept_name(
            slicer,
            source,
            (machine, process, material),
            (printer.slicing(nozzle).bed_type, plate.color_value),
        )
        if cache is not None and (found := _reuse(cache, kept, target)) is not None:
            return _result(target, slicer, tuning, found)
        command = [
            *gently(),
            str(slicer.program),
            "--load-settings", f"{machine};{process}",
            "--load-filaments", str(material),
            "--curr-bed-type", printer.slicing(nozzle).bed_type,
            "--filament-colour", plate.color_value,
            # Nos positions et nos orientations sont déjà les bonnes.
            "--arrange", "0",
            "--orient", "0",
            "--slice", "0",
            "--outputdir", str(work),
            "--export-3mf", "plateau.gcode.3mf",
            str(source),
        ]  # fmt: skip
        try:
            done = subprocess.run(
                command,
                cwd=work,
                env={**os.environ, "LC_ALL": "C"},
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=TIMEOUT_S,
                check=False,
            )
        except subprocess.TimeoutExpired as error:
            raise BrickFactoryError(f"{slicer.name} ne répond plus (1 h)") from error
        made = work / "plateau.gcode.3mf"
        if done.returncode != 0 or not made.is_file():
            raise BrickFactoryError(f"{slicer.name} : {_reason(done)}")
        report = read_report(made)
        _copy(made, target)
        if cache is not None:
            _keep(cache, kept, target)
    return _result(target, slicer, tuning, report)


def _result(target: Path, slicer: Slicer, tuning: Tuning | None, report: Report) -> Sliced:
    seconds, grams, warnings = report
    return Sliced(
        file=str(target),
        sha256=file_sha256(target),
        seconds=seconds,
        grams=grams,
        slicer=slicer.name,
        warnings=warnings,
        tuning=dict(tuning.levels) if tuning else {},
    )


def _copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    draft = target.with_name(f".{target.name}.{os.getpid()}")
    shutil.copyfile(source, draft)
    draft.replace(target)


# --- Découpes gardées -----------------------------------------------------------------
#
# Refaire les plateaux d'un modèle en laisse souvent la plupart inchangés. Mêmes pièces aux
# mêmes places, mêmes réglages, même logiciel : la découpe d'avant est rendue telle quelle.


def _kept_name(
    slicer: Slicer, source: Path, presets: Sequence[Path], choices: Sequence[str]
) -> str:
    """Tout ce dont dépend une découpe. Un détail qui change donne un autre nom."""
    program = slicer.program.resolve()
    about = program.stat()
    parts = [
        slicer.name, str(program), str(about.st_size), str(about.st_mtime_ns),
        source.name, file_sha256(source), *map(file_sha256, presets), *choices,
    ]  # fmt: skip
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def _reuse(cache: Path, name: str, target: Path) -> Report | None:
    """Remet en place une découpe gardée, si son contenu est intact."""
    for path in cache.glob(f"{name}-*.3mf"):
        try:
            if file_sha256(path) != path.stem.removeprefix(f"{name}-"):
                path.unlink()
                continue
            report = read_report(path)
            _copy(path, target)
            os.utime(path)  # servie à l'instant : la dernière à effacer
        except (OSError, BrickFactoryError):
            continue
        return report
    return None


def _keep(cache: Path, name: str, made: Path) -> None:
    """Garde une découpe. Un disque plein n'est pas une raison d'échouer."""
    with suppress(OSError):
        _copy(made, cache / f"{name}-{file_sha256(made)}.3mf")
        room = MAX_KEPT
        by_age = sorted(((p.stat(), p) for p in cache.glob("*.3mf")), key=lambda f: -f[0].st_mtime)
        for about, path in by_age:
            room -= about.st_size
            if room < 0:
                path.unlink(missing_ok=True)


def _reason(done: subprocess.CompletedProcess[bytes]) -> str:
    text = (done.stderr + b"\n" + done.stdout).decode("utf-8", "replace")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    told = [line for line in lines if "error" in line.lower()] or lines
    detail = " / ".join(told[-3:])[-400:]
    return f"échec de la découpe (code {done.returncode}). {detail}".strip()


def read_report(path: Path) -> Report:
    """Durée (s), poids (g) et avertissements d'un plateau découpé."""
    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            root = ElementTree.fromstring(archive.read(_INFO))
    except (OSError, KeyError, zipfile.BadZipFile, ElementTree.ParseError) as error:
        raise BrickFactoryError("le fichier découpé n'a pas de rapport lisible") from error
    plates = root.findall("plate")
    if len(plates) != 1 or "Metadata/plate_1.gcode" not in names:
        raise BrickFactoryError(
            f"la découpe a donné {len(plates)} plateau(x) au lieu d'un : fichier refusé"
        )
    values = {m.get("key"): m.get("value", "") for m in plates[0].findall("metadata")}
    try:
        seconds, grams = round(float(values["prediction"])), float(values["weight"])
    except (KeyError, ValueError) as error:
        raise BrickFactoryError("le rapport de découpe est incomplet") from error
    if values.get("outside") == "true":
        raise BrickFactoryError("la découpe sort du plateau : fichier refusé")
    warnings = []
    for node in plates[0].findall("warning"):
        text = node.get("msg", "")
        text = _WARNINGS.get(text, text)
        if text and text not in warnings:
            warnings.append(text)
    return seconds, grams, warnings
