"""Paramètres de fabrication : de la cote nominale à la cote imprimée.

Une pièce est toujours décrite par ses cotes nominales
(:mod:`brick_factory.parts.nominal`). Au moment de produire le maillage à
imprimer, on applique :

1. des **décalages** de diamètre ou d'épaisseur sur les éléments qui serrent
   (tenons, tubes, plots, nervures, trous Technic, axes, barres, clips),
   issus de la calibration M1–M3 ; un décalage positif rend la pièce plus serrée
   (élément mâle plus gros, ou élément femelle plus petit) ;
2. des **chanfreins d'entrée** sur les tenons et une **compensation de pied
   d'éléphant** sur l'arête basse ;
3. la **compensation du retrait** de l'ABS (mise à l'échelle XY et Z).

Les profils calibrés sont des fichiers TOML de ``profiles/calibrations/``.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from brick_factory.fabrication.profiles import FilamentProfile, load_filament

#: Noms des décalages réglés par la calibration, avec leur sens physique.
OFFSET_DESCRIPTIONS: dict[str, str] = {
    "stud": "Ø des tenons (+ = plus gros, plus serré)",
    "tube": "Ø extérieur des tubes inférieurs 2×N (+ = plus serré)",
    "pin": "Ø des plots inférieurs 1×N (+ = plus serré)",
    "rib": "Longueur des nervures intérieures qui touchent les tenons (+ = plus serré)",
    "technic_hole": "Ø des trous Technic (+ = trou plus petit, plus serré)",
    "axle": "Largeur des axes en croix (+ = plus gros, plus serré)",
    "axle_hole": "Largeur des trous en croix (+ = trou plus petit, plus serré)",
    "technic_pin": "Ø des pins Technic (+ = plus gros, plus serré)",
    "bar": "Ø des barres (+ = plus grosse, plus serrée)",
    "clip": "Ouverture des clips (+ = clip plus fermé, plus serré)",
}


class Offsets(BaseModel):
    """Décalages en mm, appliqués au diamètre (ou à la largeur) de l'élément."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    stud: float = 0.0
    tube: float = 0.0
    pin: float = 0.0
    rib: float = 0.0
    technic_hole: float = 0.0
    axle: float = 0.0
    axle_hole: float = 0.0
    technic_pin: float = 0.0
    bar: float = 0.0
    clip: float = 0.0


class FabricationParams(BaseModel):
    """Tout ce qui sépare la géométrie nominale de la géométrie imprimée."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    offsets: Offsets = Field(default_factory=Offsets)
    xy_shrink_percent: float = 0.0
    """Retrait de l'ABS dans le plan : la pièce est agrandie pour le compenser."""
    z_shrink_percent: float = 0.0
    stud_chamfer: float = 0.0
    """Chanfrein en haut des tenons (mm), aide à l'insertion."""
    elephant_foot: float = 0.0
    """Chanfrein sur l'arête basse extérieure (mm), compense l'écrasement de la 1re couche."""
    source: str = "nominal"
    """Origine des valeurs (nominal, profil filament, profil calibré…)."""

    @property
    def xy_scale(self) -> float:
        """Facteur d'échelle XY : une pièce qui rétrécit de s % est agrandie de 1/(1−s)."""
        return 1.0 / (1.0 - self.xy_shrink_percent / 100.0)

    @property
    def z_scale(self) -> float:
        return 1.0 / (1.0 - self.z_shrink_percent / 100.0)

    @property
    def is_nominal(self) -> bool:
        return (
            self.offsets == Offsets()
            and self.xy_shrink_percent == 0.0
            and self.z_shrink_percent == 0.0
            and self.stud_chamfer == 0.0
            and self.elephant_foot == 0.0
        )

    def with_offsets(self, **changes: float) -> FabricationParams:
        """Copie avec certains décalages remplacés (utilisé par les éprouvettes)."""
        return self.model_copy(update={"offsets": self.offsets.model_copy(update=changes)})

    def summary(self) -> dict[str, Any]:
        return self.model_dump()


NOMINAL_FAB = FabricationParams()
"""Géométrie nominale pure : sert aux comparaisons avec LDraw et aux tests."""


def from_filament(filament: FilamentProfile) -> FabricationParams:
    """Paramètres de départ d'un filament non calibré : retrait seul, chanfreins usuels."""
    return FabricationParams(
        xy_shrink_percent=filament.shrinkage.xy_percent,
        z_shrink_percent=filament.shrinkage.z_percent,
        stud_chamfer=0.2,
        elephant_foot=0.2,
        source=f"filament:{filament.id}",
    )


class CalibrationProfile(BaseModel):
    """Profil calibré : une imprimante + buse + filament (marque, couleur)."""

    model_config = ConfigDict(extra="forbid")

    id: str
    printer: str
    nozzle_mm: float
    filament: str
    color: str
    status: str = "en cours"
    fabrication: FabricationParams
    notes: str = ""

    def to_toml(self) -> str:
        """Sérialise le profil en TOML (format simple, sans dépendance)."""
        fab = self.fabrication
        lines = [
            f"id = {_toml_str(self.id)}",
            f"printer = {_toml_str(self.printer)}",
            f"nozzle_mm = {self.nozzle_mm}",
            f"filament = {_toml_str(self.filament)}",
            f"color = {_toml_str(self.color)}",
            f"status = {_toml_str(self.status)}",
            f"notes = {_toml_str(self.notes)}",
            "",
            "[fabrication]",
            f"xy_shrink_percent = {fab.xy_shrink_percent}",
            f"z_shrink_percent = {fab.z_shrink_percent}",
            f"stud_chamfer = {fab.stud_chamfer}",
            f"elephant_foot = {fab.elephant_foot}",
            f"source = {_toml_str(fab.source)}",
            "",
            "[fabrication.offsets]",
            *(f"{name} = {value}" for name, value in fab.offsets.model_dump().items()),
            "",
        ]
        return "\n".join(lines)


def _toml_str(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def load_calibration(path: Path) -> CalibrationProfile:
    with path.open("rb") as handle:
        return CalibrationProfile.model_validate(tomllib.load(handle))


def save_calibration(profile: CalibrationProfile, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(profile.to_toml(), encoding="utf-8")
    return path


def resolve(
    *,
    nominal: bool = False,
    filament: str = "abs_generic",
    calibration: Path | None = None,
    profiles_dir: Path | None = None,
) -> FabricationParams:
    """Paramètres à utiliser : nominal, profil calibré (prioritaire) ou profil filament."""
    if nominal:
        return NOMINAL_FAB
    if calibration is not None:
        return load_calibration(calibration).fabrication
    return from_filament(load_filament(filament, profiles_dir))
