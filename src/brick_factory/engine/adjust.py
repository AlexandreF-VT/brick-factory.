"""Retouches d'une forme avant la mise en briques : poussière, orientation, proportions."""

from __future__ import annotations

import cmath
import math
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    import trimesh

#: Morceau plus petit que cette part de la surface, et hors de l'objet : une poussière.
_DUST = 0.01
#: Part des parois qui doit s'accorder sur une direction ; en dessous, l'objet est rond.
_CLEAR = 0.05


def drop_dust(meshes: Sequence[trimesh.Trimesh]) -> tuple[list[trimesh.Trimesh], int]:
    """Retire les petits morceaux qui flottent autour de l'objet reconstruit.

    Ils fausseraient l'échelle, calculée sur l'encombrement. Un petit morceau posé sur
    l'objet (un œil, un bouton) est gardé.
    """
    import numpy as np

    from brick_factory.engine.form import components

    parts = []
    for number, mesh in enumerate(meshes):
        label = components(mesh)
        area = np.bincount(label, weights=mesh.area_faces)
        for k in range(len(area)):
            points = mesh.triangles[label == k].reshape(-1, 3)
            parts.append((number, k, float(area[k]), points.min(axis=0), points.max(axis=0)))
        mesh.metadata["_label"] = label
    total = sum(p[2] for p in parts)
    big = [p for p in parts if p[2] >= _DUST * total] or parts
    low, high = np.min([p[3] for p in big], axis=0), np.max([p[4] for p in big], axis=0)
    slack = 0.01 * float((high - low).max())
    dust = {
        (n, k)
        for n, k, area, a, b in parts
        if area < _DUST * total and ((b < low - slack) | (a > high + slack)).any()
    }
    kept = []
    for number, mesh in enumerate(meshes):
        label = mesh.metadata.pop("_label")
        gone = [k for n, k in dust if n == number]
        if gone:
            mesh = mesh.copy()
            mesh.update_faces(~np.isin(label, gone))
        if len(mesh.faces):
            kept.append(mesh)
    return kept, len(dust)


def adjust(
    meshes: Sequence[trimesh.Trimesh],
    turn: float | Literal["auto"] = 0.0,
    stretch: tuple[float, float, float] = (1.0, 1.0, 1.0),
    trim: float = 0.0,
) -> tuple[list[trimesh.Trimesh], float]:
    """Tourne autour de la verticale, coupe le bas, étire. Renvoie aussi l'angle appliqué.

    ``turn`` : degrés, sens inverse des aiguilles vu de dessus ; « auto » aligne l'objet sur
    la grille. ``trim`` : part de la hauteur retirée en bas (socle ou table reconstruits par
    erreur). ``stretch`` : largeur, profondeur, hauteur, après rotation.
    """
    import numpy as np

    angle = straighten(meshes) if turn == "auto" else float(turn)
    if not angle and not trim and stretch == (1.0, 1.0, 1.0):
        return list(meshes), 0.0
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    matrix = np.eye(4)
    matrix[:3, :3] = np.diag(stretch) @ np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])
    low = min(float(m.bounds[0][2]) for m in meshes)
    high = max(float(m.bounds[1][2]) for m in meshes)
    cut = low + trim * (high - low)
    done = []
    for mesh in meshes:
        part: Any = mesh.copy()
        if trim:
            part.update_faces((part.triangles[:, :, 2] > cut).any(axis=1))
            if not len(part.faces):
                continue
            part.vertices[:, 2] = np.maximum(part.vertices[:, 2], cut)
        part.apply_transform(matrix)
        done.append(part)
    return done, angle


def straighten(meshes: Sequence[trimesh.Trimesh]) -> float:
    """Angle (−45 à 45°) qui aligne l'objet sur la grille ; 0 s'il est rond ou déjà droit.

    Les parois votent pour leur direction, à un quart de tour près. Celles d'un cylindre
    s'annulent : un objet rond suit alors son allongement (l'anse d'une tasse), et une boule
    ne tourne pas.
    """
    import numpy as np

    total, vote = 0.0, 0j
    for mesh in meshes:
        normals = np.asarray(mesh.face_normals)
        side = np.hypot(normals[:, 0], normals[:, 1])
        weight = np.asarray(mesh.area_faces) * side**2
        direction = np.arctan2(normals[:, 1], normals[:, 0])
        vote += complex((weight * np.exp(4j * direction)).sum())
        total += float(weight.sum())
    if total <= 0 or abs(vote) < _CLEAR * total:
        angle = -_lengthwise(meshes)
    else:
        angle = -math.degrees(cmath.phase(vote)) / 4
    return round(angle, 1) if abs(angle) >= 1 else 0.0


def _lengthwise(meshes: Sequence[trimesh.Trimesh]) -> float:
    """Direction de l'allongement vu de dessus (−45 à 45°, à un quart de tour près)."""
    import numpy as np

    points = np.concatenate([np.asarray(m.triangles_center)[:, :2] for m in meshes])
    weights = np.concatenate([np.asarray(m.area_faces) for m in meshes])
    if weights.sum() <= 0:
        return 0.0
    spread, axes = np.linalg.eigh(np.cov(points.T, aweights=weights))
    if spread[1] < 1.1 * spread[0]:
        return 0.0
    angle = math.degrees(math.atan2(axes[1, 1], axes[0, 1]))
    return (angle + 45) % 90 - 45
