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

if TYPE_CHECKING:
    import trimesh

Length = Annotated[float, Field(gt=0, le=10_000)]
Place = Annotated[float, Field(ge=-10_000, le=10_000)]
MAX_VOLUMES = 200
Point = tuple[float, float, float]
#: Contours de côté 1, dans l'ordre du tour.
SQUARE = [(-0.5, -0.5), (0.5, -0.5), (0.5, 0.5), (-0.5, 0.5)]
CIRCLE = [
    (math.cos(2 * math.pi * k / 48) / 2, math.sin(2 * math.pi * k / 48) / 2) for k in range(48)
]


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


def build(volumes: Sequence[Volume]) -> list[trimesh.Trimesh]:
    """Maillages colorés, prêts pour le moteur."""
    if not 1 <= len(volumes) <= MAX_VOLUMES:
        raise BrickFactoryError(f"donner de 1 à {MAX_VOLUMES} volumes")
    return [_mesh(volume, points) for volume in volumes for points in _solids(volume)]


def _solids(volume: Volume) -> list[list[Point]]:
    """Sommets du volume, ou de chaque pan d'un tube : le moteur réunit les pans."""
    if not volume.hollow:
        return [_points(volume)]
    if volume.shape not in ("box", "cylinder"):
        raise BrickFactoryError("hollow : seulement pour une boîte ou un cylindre")
    outline = SQUARE if volume.shape == "box" else CIRCLE[::2]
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
    a = math.radians(volume.turn)
    matrix = np.eye(4)
    matrix[:2, :2] = [[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]]
    matrix[:3, 3] = volume.at
    mesh.apply_transform(matrix)
    value = resolve_color(volume.color).value
    mesh.visual.face_colors = (*(int(value[i : i + 2], 16) for i in (1, 3, 5)), 255)
    return mesh


def _prism(base: Sequence[tuple[float, float]], top: float) -> list[Point]:
    return [(x, y, -0.5) for x, y in base] + [(x * top, y * top, 0.5) for x, y in base]


def _points(volume: Volume) -> list[Point]:
    circle, square = CIRCLE, SQUARE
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
            rings = [math.pi * k / 24 for k in range(25)]
            return [
                (x * math.sin(r), y * math.sin(r), math.cos(r) / 2)
                for r in rings
                for x, y in circle
            ]
