"""Modèle en briques : la liste que Claude écrit, et sa traduction en LDraw."""

from __future__ import annotations

from collections import Counter
from functools import cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from brick_factory.errors import BrickFactoryError
from brick_factory.parts.colors import resolve_color
from brick_factory.parts.placement import (
    Transform,
    bounds,
    ldraw_line,
    placed_size,
    resolve_part,
    transform_line,
)
from brick_factory.sources.ldraw_geometry import LDrawLibrary, OverlayLibrary
from brick_factory.sources.ldraw_text import references

MAX_BRICKS = 12_000


class Brick(BaseModel):
    """Une brique posée sur la grille."""

    model_config = ConfigDict(extra="forbid")

    part: str = Field(description="Identifiant du catalogue (brick_2x4) ou numéro LDraw (3001)")
    color: str | int = Field("rouge", description="Nom (rouge, gris clair…) ou code LDraw")
    x: float = Field(0, description="Bord gauche, en tenons (vers la droite)", ge=-1000, le=1000)
    y: float = Field(0, description="Bord avant, en tenons (vers le fond)", ge=-1000, le=1000)
    z: float = Field(0, description="Dessous, en plaques (une brique = 3)", ge=-1000, le=3000)
    rot: Literal[0, 90, 180, 270] = Field(0, description="Rotation vue de dessus, sens direct")
    step: int = Field(1, description="Étape de montage", ge=1, le=10000)
    transform: Transform | None = Field(
        None,
        description="Pièce importée hors grille ou inclinée : position et matrice LDraw "
        "(12 nombres). Remplace x, y, z et rot ; à recopier tel quel",
    )


class PlacedBrick(BaseModel):
    """Brique vérifiée : noms et codes définitifs, emprise calculée."""

    part: str
    ldraw_id: str
    name: str
    color_code: int
    color_name: str
    color_value: str
    x: float
    y: float
    z: float
    rot: Literal[0, 90, 180, 270]
    size: tuple[float, float]
    step: int
    transform: Transform | None = None
    """Placement LDraw exact d'une pièce importée ; x, y, z donnent alors son encombrement."""
    flexible: bool = False
    """Pièce souple (tuyau, câble) dont le fichier du set décrit la forme."""


class BrickModel(BaseModel):
    """Contenu d'une version (``model.json``)."""

    title: str
    bricks: list[PlacedBrick]
    embedded: dict[str, str] = Field(default_factory=dict)
    """Pièces fournies par le modèle lui-même (nom de fichier → contenu LDraw)."""

    @property
    def steps(self) -> int:
        return max((b.step for b in self.bricks), default=0)

    def bom(self) -> list[dict[str, Any]]:
        """Liste de pièces par type et couleur, les plus nombreuses d'abord."""
        counts = Counter((b.part, b.color_code) for b in self.bricks)
        first = {(b.part, b.color_code): b for b in reversed(self.bricks)}
        rows = [
            {
                "part": part,
                "ldraw": first[part, code].ldraw_id,
                "name": first[part, code].name,
                "color": first[part, code].color_name,
                "color_code": code,
                "color_value": first[part, code].color_value,
                "count": count,
            }
            for (part, code), count in counts.items()
        ]
        return sorted(rows, key=lambda r: (-r["count"], r["name"], r["color"]))

    def to_ldraw(self, library: LDrawLibrary | None = None) -> str:
        """Fichier LDraw (.ldr), une étape ``0 STEP`` entre deux groupes de briques."""
        title = " ".join(self.title.split())
        lines = ["0 FILE model.ldr"] if self.embedded else []
        lines += [f"0 {title}", "0 Name: model.ldr", "0 Author: Brick Factory"]
        step = 1
        find = cache(lambda ldraw_id: resolve_part(ldraw_id, library))
        for brick in self.bricks:
            if brick.step != step:
                lines.append("0 STEP")
                step = brick.step
            if brick.transform is not None:
                name = f"{brick.ldraw_id}.dat"
                lines.append(transform_line(name, brick.color_code, brick.transform))
                continue
            part = find(brick.ldraw_id)
            lines.append(ldraw_line(part, brick.color_code, brick.x, brick.y, brick.z, brick.rot))
        lines.append("0 STEP")
        for name, text in self.embedded.items():
            lines += [f"0 FILE {name}", text.strip()]
        return "\n".join(lines) + "\n"


def place(
    title: str,
    bricks: list[Brick],
    library: LDrawLibrary | None = None,
    ldraw_root: Path | None = None,
    embedded: dict[str, str] | None = None,
) -> BrickModel:
    """Vérifie pièces et couleurs, calcule les emprises et trie par étape.

    ``embedded`` : pièces apportées par la version précédente d'un set importé ;
    seules celles qui servent encore sont gardées.
    """
    if not bricks:
        raise BrickFactoryError("le modèle est vide : donner au moins une brique")
    if len(bricks) > MAX_BRICKS:
        raise BrickFactoryError(f"trop de briques : {len(bricks)} (maximum {MAX_BRICKS})")
    if library is not None and embedded:
        library = OverlayLibrary(library, embedded)
    placed = []
    find = cache(lambda name: resolve_part(name, library))
    for index, brick in enumerate(bricks, start=1):
        try:
            part = find(brick.part)
            color = resolve_color(brick.color, ldraw_root)
        except BrickFactoryError as error:
            raise type(error)(f"brique n° {index} : {error}") from error
        x, y, z, size = brick.x, brick.y, brick.z, placed_size(part.alignment, brick.rot)
        if brick.transform is not None and library is not None:
            x, y, z, size = bounds(library, part.ldraw_id, brick.transform)
        placed.append(
            PlacedBrick(
                part=part.part_id,
                ldraw_id=part.ldraw_id,
                name=part.name,
                color_code=color.code,
                color_name=color.name,
                color_value=color.value,
                x=x,
                y=y,
                z=z,
                rot=brick.rot,
                size=size,
                step=brick.step,
                transform=brick.transform,
                flexible="!LDCAD CONTENT" in (embedded or {}).get(part.file_name, ""),
            )
        )
    placed.sort(key=lambda b: b.step)
    return BrickModel(title=title, bricks=placed, embedded=used_files(placed, embedded or {}))


def used_files(bricks: list[PlacedBrick], files: dict[str, str]) -> dict[str, str]:
    """Pièces embarquées dont le modèle a besoin, sous-fichiers compris."""
    used: dict[str, str] = {}
    queue = [f"{b.ldraw_id}.dat" for b in bricks]
    while queue:
        name = queue.pop()
        if name in files and name not in used:
            used[name] = files[name]
            queue += references(files[name])
    return dict(sorted(used.items()))
