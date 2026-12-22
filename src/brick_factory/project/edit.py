"""Modifier un modèle sans réécrire toute la liste des briques (plan v3, mode C)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from brick_factory.errors import BrickFactoryError
from brick_factory.parts.colors import resolve_color
from brick_factory.parts.placement import PLATE_LDU, STUD_LDU, Transform, resolve_part
from brick_factory.project.model import Brick, BrickModel, PlacedBrick
from brick_factory.sources.ldraw_geometry import LDrawLibrary


class Selection(BaseModel):
    """Briques visées : toutes les conditions données doivent être vraies."""

    model_config = ConfigDict(extra="forbid")

    pieces: list[int] | None = Field(None, description="Numéros de pièces (à partir de 1)")
    part: str | None = Field(None, description="Identifiant ou numéro LDraw de la pièce")
    color: str | int | None = Field(None, description="Couleur actuelle")
    step: int | None = Field(None, description="Étape de montage")
    box: tuple[float, float, float, float, float, float] | None = Field(
        None,
        description="Zone x0, y0, z0, x1, y1, z1 (tenons et plaques) : prend les pièces dont le "
        "centre du dessous y est",
    )
    everything: bool = Field(False, description="Toutes les briques")

    @model_validator(mode="after")
    def _not_empty(self) -> Selection:
        if not self.everything and self.model_dump(exclude_none=True) == {"everything": False}:
            raise ValueError("sélection vide : donner pieces, part, color, step, box ou everything")
        return self


class Edit(BaseModel):
    """Une modification. Les numéros de pièces sont ceux de la version de départ."""

    model_config = ConfigDict(extra="forbid")

    action: Literal["recolor", "move", "delete", "replace", "add"]
    select: Selection | None = Field(None, description="Pièces visées (inutile pour add)")
    color: str | int | None = Field(None, description="recolor : nouvelle couleur")
    part: str | None = Field(None, description="replace : nouvelle pièce, même coin et rotation")
    dx: float = Field(0, description="move : décalage en tenons", ge=-1000, le=1000)
    dy: float = Field(0, description="move : décalage en tenons", ge=-1000, le=1000)
    dz: float = Field(0, description="move : décalage en plaques", ge=-1000, le=1000)
    bricks: list[Brick] | None = Field(None, description="add : briques à ajouter")


def to_brick(placed: PlacedBrick) -> Brick:
    return Brick(
        part=placed.ldraw_id,
        color=placed.color_code,
        x=placed.x,
        y=placed.y,
        z=placed.z,
        rot=placed.rot,
        step=placed.step,
        transform=placed.transform,
    )


def apply_edits(
    model: BrickModel, edits: list[Edit], library: LDrawLibrary | None = None
) -> tuple[list[Brick], list[str]]:
    """Nouvelle liste de briques, et ce que chaque modification a touché."""
    bricks: dict[int, Brick] = {n: to_brick(b) for n, b in enumerate(model.bricks, start=1)}
    added: list[Brick] = []
    report = []
    root = library.root if library else None
    for number, edit in enumerate(edits, start=1):
        if edit.action == "add":
            if not edit.bricks:
                raise BrickFactoryError(f"modification {number} : add demande bricks")
            added += edit.bricks
            report.append(f"{len(edit.bricks)} pièce(s) ajoutée(s)")
            continue
        if edit.select is None:
            raise BrickFactoryError(f"modification {number} : {edit.action} demande select")
        chosen = [n for n in _selected(model, bricks, edit.select, library) if n in bricks]
        if not chosen:
            raise BrickFactoryError(f"modification {number} : aucune pièce ne correspond")
        if edit.action == "delete":
            for n in chosen:
                del bricks[n]
            report.append(f"{len(chosen)} pièce(s) retirée(s)")
            continue
        if edit.action == "recolor":
            if edit.color is None:
                raise BrickFactoryError(f"modification {number} : recolor demande color")
            color = resolve_color(edit.color, root)
            changes: dict[str, object] = {"color": color.code}
            report.append(f"{len(chosen)} pièce(s) en {color.name}")
        elif edit.action == "replace":
            if edit.part is None:
                raise BrickFactoryError(f"modification {number} : replace demande part")
            part = resolve_part(edit.part, library)
            if any(bricks[n].transform is not None for n in chosen):
                raise BrickFactoryError(
                    f"modification {number} : pièce inclinée ou hors grille, non remplaçable ; "
                    "la retirer (delete) puis ajouter la nouvelle (add)"
                )
            changes = {"part": part.part_id if part.spec else part.ldraw_id}
            report.append(f"{len(chosen)} pièce(s) remplacée(s) par {part.name}")
        else:
            report.append(f"{len(chosen)} pièce(s) déplacée(s)")
        for n in chosen:
            brick = bricks[n]
            if edit.action == "move":
                changes = _moved(brick, edit)
            # Repasser par la validation : une position hors limites est refusée.
            bricks[n] = Brick.model_validate({**brick.model_dump(), **changes})
    return [*bricks.values(), *added], report


def _moved(brick: Brick, edit: Edit) -> dict[str, object]:
    changes: dict[str, object] = {
        "x": brick.x + edit.dx,
        "y": brick.y + edit.dy,
        "z": brick.z + edit.dz,
    }
    if brick.transform is not None:
        x, y, z, *matrix = brick.transform
        moved = (x + edit.dx * STUD_LDU, y - edit.dz * PLATE_LDU, z + edit.dy * STUD_LDU, *matrix)
        changes["transform"] = _as_transform(moved)
    return changes


def _as_transform(values: tuple[float, ...]) -> Transform:
    a, b, c, d, e, f, g, h, i, j, k, m = values
    return (a, b, c, d, e, f, g, h, i, j, k, m)


def _selected(
    model: BrickModel,
    bricks: dict[int, Brick],
    select: Selection,
    library: LDrawLibrary | None,
) -> list[int]:
    count = len(model.bricks)
    for n in select.pieces or []:
        if not 1 <= n <= count:
            raise BrickFactoryError(f"pièce n° {n} inconnue (le modèle en a {count})")
    wanted = set(select.pieces) if select.pieces is not None else None
    ldraw_id = resolve_part(select.part, library).ldraw_id if select.part else None
    root = library.root if library else None
    code = resolve_color(select.color, root).code if select.color is not None else None
    found = []
    for n, placed in enumerate(model.bricks, start=1):
        if n not in bricks:
            continue
        # Couleur et position d'origine : l'ordre des modifications ne change pas le choix.
        if (
            (wanted is not None and n not in wanted)
            or (ldraw_id is not None and placed.ldraw_id != ldraw_id)
            or (code is not None and placed.color_code != code)
            or (select.step is not None and placed.step != select.step)
            or (select.box is not None and not _in_box(placed, select.box))
        ):
            continue
        found.append(n)
    return found


def _in_box(brick: PlacedBrick, box: tuple[float, float, float, float, float, float]) -> bool:
    x0, y0, z0, x1, y1, z1 = box
    x, y = brick.x + brick.size[0] / 2, brick.y + brick.size[1] / 2
    return x0 <= x <= x1 and y0 <= y <= y1 and z0 <= brick.z <= z1
