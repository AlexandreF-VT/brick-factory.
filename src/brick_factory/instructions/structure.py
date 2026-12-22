"""Sous-ensembles et étapes voulus par l'auteur d'un modèle importé.

``model.json`` est une liste à plat. Le fichier d'origine d'un set (``source.mpd``) dit en
plus quelles pièces forment un sous-ensemble et dans quel ordre on les pose. On le relit
et on retrouve chaque pièce, par son numéro et sa position : une pièce recolorée garde sa
place dans la notice, une pièce ajoutée ou déplacée rejoint le modèle principal.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from brick_factory.checks.shapes import frame
from brick_factory.parts.placement import grid_transform, resolve_part
from brick_factory.project.model import BrickModel, PlacedBrick
from brick_factory.sources.ldraw_geometry import LDrawLibrary, OverlayLibrary

if TYPE_CHECKING:
    import numpy as np

#: Un sous-modèle de deux pièces ou moins est posé directement.
_SMALL = 2


@dataclass(eq=False)
class Node:
    """Sous-ensemble : des étapes, faites de pièces (rang dans le modèle) et de sous-ensembles."""

    name: str
    matrix: np.ndarray
    """Repère du sous-ensemble dans le modèle (4 × 4, redressé)."""
    steps: list[list[int | Node]] = field(default_factory=list)

    def pieces(self) -> list[int]:
        found: list[int] = []
        for step in self.steps:
            for entry in step:
                found += entry.pieces() if isinstance(entry, Node) else [entry]
        return found


def matrices(model: BrickModel, library: LDrawLibrary) -> list[np.ndarray]:
    """Position (4 × 4, repère redressé) de chaque pièce."""
    overlay = OverlayLibrary(library, model.embedded) if model.embedded else library
    parts = {}
    result = []
    for brick in model.bricks:
        if brick.transform is not None:
            result.append(frame(brick.transform))
            continue
        if brick.ldraw_id not in parts:
            parts[brick.ldraw_id] = resolve_part(brick.ldraw_id, overlay)
        result.append(
            frame(grid_transform(parts[brick.ldraw_id], brick.x, brick.y, brick.z, brick.rot))
        )
    return result


def read_structure(
    source: str, model: BrickModel, placed: list[np.ndarray], library: LDrawLibrary
) -> Node | None:
    """Arbre des sous-ensembles de ``source``, limité aux pièces présentes dans ``model``."""
    from brick_factory.sources.ldraw_model import _Reader

    reader = _Reader(source, library)
    slots: dict[tuple[str, tuple[int, ...]], list[int]] = defaultdict(list)
    for index, (brick, matrix) in enumerate(zip(model.bricks, placed, strict=True)):
        slots[_slot(brick, matrix)].append(index)
    for waiting in slots.values():
        waiting.reverse()

    def build(name: str, matrix: np.ndarray) -> Node:
        node = Node(_label(name), _upright(matrix))
        for group in reader._steps(reader.sections[name]):
            step: list[int | Node] = []
            for ref, _, local in group:
                here = matrix @ local
                if ref in reader.sections and ref not in reader.leaves:
                    child = build(ref, here)
                    inside = child.pieces()
                    if len(inside) <= _SMALL:
                        step += inside
                    else:
                        step.append(child)
                    continue
                file_name, exact = reader.follow_moves(reader.leaves.get(ref, ref), here)
                key = (file_name.removesuffix(".dat"), _rounded(_upright(exact)))
                if slots.get(key):
                    step.append(slots[key].pop())
            if step:
                node.steps.append(step)
        return node

    import numpy as np

    root = build(reader.root, np.eye(4))
    known = set(root.pieces())
    if len(known) < len(model.bricks) / 2:
        return None  # ce fichier ne décrit plus ce modèle
    left = [i for i in range(len(model.bricks)) if i not in known]
    if left:
        root.steps.append(list(left))
    return root


def _slot(brick: PlacedBrick, matrix: np.ndarray) -> tuple[str, tuple[int, ...]]:
    return brick.ldraw_id, _rounded(matrix)


def _rounded(matrix: np.ndarray) -> tuple[int, ...]:
    """Position au demi-LDU et orientation au dixième, en entiers."""
    turn = (matrix[:3, :3] * 10 + 0.013).round().astype(int).ravel().tolist()
    return (*(matrix[:3, 3] * 2 + 0.013).round().astype(int).tolist(), *turn)


def _upright(matrix: np.ndarray) -> np.ndarray:
    values = (*matrix[:3, 3].tolist(), *matrix[:3, :3].ravel().tolist())
    return frame(values)


def _label(name: str) -> str:
    return name.rsplit("/", 1)[-1].rsplit(".", 1)[0]
