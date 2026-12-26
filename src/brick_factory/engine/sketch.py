"""Création directe : un objet décrit par quelques volumes simples, sans photo ni fichier 3D.

Claude traduit une description (ou des photos qu'il regarde) en volumes ; le moteur les met
en briques. Unité libre, x vers la droite, y vers le fond, z vers le haut, l'avant vers −y.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import TYPE_CHECKING, Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from brick_factory.errors import BrickFactoryError
from brick_factory.parts.colors import resolve_color
from brick_factory.parts.mesh import subtract

if TYPE_CHECKING:
    import numpy as np
    import trimesh

Length = Annotated[float, Field(gt=0, le=10_000)]
Place = Annotated[float, Field(ge=-10_000, le=10_000)]
Angle = Annotated[float, Field(ge=-360, le=360)]
MAX_VOLUMES = 200
Point = tuple[float, float, float]
#: Contours de côté 1, dans l'ordre du tour.
SQUARE = [(-0.5, -0.5), (0.5, -0.5), (0.5, 0.5), (-0.5, 0.5)]
#: Côtés d'un cercle : assez pour des briques. Une forme imprimée lisse en demande plus.
ROUND = 48


def _circle(sides: int) -> list[tuple[float, float]]:
    turns = [2 * math.pi * k / sides for k in range(sides)]
    return [(math.cos(a) / 2, math.sin(a) / 2) for a in turns]


class Volume(BaseModel):
    """Volume simple, posé par le centre de son dessous."""

    model_config = ConfigDict(extra="forbid")

    shape: Literal["box", "cylinder", "ellipsoid", "cone", "roof", "wedge"]
    """``roof`` : toit à deux pentes, faîte selon x ; ``wedge`` : une pente, basse à l'avant."""
    size: tuple[Length, Length, Length]
    """Largeur (x), profondeur (y), hauteur (z), avant rotation."""
    at: tuple[Place, Place, Place] = (0.0, 0.0, 0.0)
    """Centre du dessous."""
    color: str | int = "gris clair"
    axis: Literal["x", "y", "z"] = "z"
    """Axe d'un cylindre ou d'un cône ; ``size`` reste l'encombrement final."""
    top: float = Field(1.0, ge=0.0, le=1.0)
    """Boîte ou cylindre : largeur du dessus par rapport au dessous (1 = droit)."""
    hollow: float = Field(0.0, ge=0.0, le=0.95)
    """Boîte ou cylindre : tube ouvert ; largeur du vide par rapport à l'extérieur."""
    turn: float = Field(0.0, ge=-360, le=360)
    """Rotation autour de la verticale, en degrés."""
    tilt: tuple[Angle, Angle] = (0.0, 0.0)
    """Inclinaison autour de x puis de y, en degrés, le point ``at`` restant fixe."""
    cut: bool = False
    """Retire de la matière aux volumes donnés avant lui : trou, encoche, évidement."""


def build(volumes: Sequence[Volume], sides: int = ROUND) -> list[trimesh.Trimesh]:
    """Maillages colorés, prêts pour le moteur. ``sides`` : finesse des courbes."""
    if not 1 <= len(volumes) <= MAX_VOLUMES:
        raise BrickFactoryError(f"donner de 1 à {MAX_VOLUMES} volumes")
    solids: list[trimesh.Trimesh] = []
    for volume in volumes:
        made = [_mesh(volume, points) for points in _solids(volume, sides)]
        if not volume.cut:
            solids += made
            continue
        carved = [(solid, subtract(solid, made)) for solid in solids]
        solids = [_painted(left, solid) for solid, left in carved if len(left.faces)]
        if not solids:
            raise BrickFactoryError("un volume « cut » a tout retiré, ou il n'y a rien avant lui")
    return solids


def _painted(mesh: Any, like: Any) -> Any:
    mesh.visual.face_colors = like.visual.face_colors[0]
    return mesh


def _solids(volume: Volume, sides: int) -> list[list[Point]]:
    """Sommets du volume, ou de chaque pan d'un tube : le moteur réunit les pans."""
    if not volume.hollow:
        return [_points(volume, sides)]
    if volume.shape not in ("box", "cylinder"):
        raise BrickFactoryError("hollow : seulement pour une boîte ou un cylindre")
    outline = SQUARE if volume.shape == "box" else _circle(sides // 2)
    walls = []
    for (ax, ay), (bx, by) in zip(outline, [*outline[1:], outline[0]], strict=True):
        ring = [(ax, ay), (bx, by), (ax * volume.hollow, ay * volume.hollow)]
        ring.append((bx * volume.hollow, by * volume.hollow))
        walls.append(_prism(ring, volume.top))
    return walls


def _mesh(volume: Volume, corners: list[Point]) -> Any:
    import numpy as np
    import trimesh

    points = np.array(corners, dtype=float)  # dans un cube de côté 1, centré
    if volume.axis != "z" and volume.shape in ("cylinder", "cone"):
        order = [2, 1, 0] if volume.axis == "x" else [0, 2, 1]
        points = points[:, order]
    points = points * np.array(volume.size) + np.array([0, 0, volume.size[2] / 2])
    mesh = trimesh.convex.convex_hull(points)
    matrix = np.eye(4)
    matrix[:3, :3] = _turn(2, volume.turn) @ _turn(1, volume.tilt[1]) @ _turn(0, volume.tilt[0])
    matrix[:3, 3] = volume.at
    mesh.apply_transform(matrix)
    value = resolve_color(volume.color).value
    mesh.visual.face_colors = (*(int(value[i : i + 2], 16) for i in (1, 3, 5)), 255)
    return mesh


def _turn(axis: int, degrees: float) -> np.ndarray:
    """Rotation autour de x (0), y (1) ou z (2)."""
    import numpy as np

    a = math.radians(degrees)
    i, j = (axis + 1) % 3, (axis + 2) % 3
    matrix = np.eye(3)
    matrix[i, i] = matrix[j, j] = math.cos(a)
    matrix[i, j], matrix[j, i] = -math.sin(a), math.sin(a)
    return matrix


def _prism(base: Sequence[tuple[float, float]], top: float) -> list[Point]:
    return [(x, y, -0.5) for x, y in base] + [(x * top, y * top, 0.5) for x, y in base]


def _points(volume: Volume, sides: int) -> list[Point]:
    circle, square = _circle(sides), SQUARE
    match volume.shape:
        case "box" | "cylinder" | "cone":
            base = square if volume.shape == "box" else circle
            top = 0.0 if volume.shape == "cone" else volume.top
            return _prism(base, top)
        case "roof":
            return [(x, y, -0.5) for x, y in square] + [(x, 0.0, 0.5) for x in (-0.5, 0.5)]
        case "wedge":
            return [(x, y, -0.5) for x, y in square] + [(x, 0.5, 0.5) for x in (-0.5, 0.5)]
        case _:
            half = sides // 2
            rings = [math.pi * k / half for k in range(half + 1)]
            return [
                (x * math.sin(r), y * math.sin(r), math.cos(r) / 2)
                for r in rings
                for x, y in circle
            ]
