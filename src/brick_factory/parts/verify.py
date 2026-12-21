"""Génération et vérification du catalogue : contrôles de maillage et comparaison LDraw."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from brick_factory.checks.mesh import MeshReport, check_mesh
from brick_factory.geometry.fabrication import NOMINAL_FAB, FabricationParams
from brick_factory.parts.spec import Family, PartSpec
from brick_factory.sources.ldraw_geometry import (
    Comparison,
    LDrawFileNotFoundError,
    LDrawLibrary,
    compare_extents,
    part_extents,
)

_ANY_ORIENTATION = frozenset({Family.TECHNIC_AXLE, Family.TECHNIC_PIN})


@dataclass
class PartResult:
    spec: PartSpec
    mesh: MeshReport
    ldraw: Comparison | None = None
    ldraw_missing: bool = False

    @property
    def ok(self) -> bool:
        return self.mesh.ok and (self.ldraw is None or self.ldraw.ok)

    def as_dict(self) -> dict[str, Any]:
        return {
            "part_id": self.spec.part_id,
            "name": self.spec.display_name,
            "ldraw_id": self.spec.ldraw_id,
            "ok": self.ok,
            "mesh": self.mesh.as_dict(),
            "ldraw_deltas_mm": self.ldraw.deltas_mm if self.ldraw else None,
            "ldraw_missing": self.ldraw_missing,
        }


def verify_parts(
    specs: Iterable[PartSpec],
    library: LDrawLibrary | None = None,
    fab: FabricationParams = NOMINAL_FAB,
    stl_dir: Path | None = None,
) -> list[PartResult]:
    """Construit chaque pièce, contrôle son maillage et la compare à LDraw si possible.

    La comparaison LDraw se fait sur la géométrie nominale (``fab`` nominal) :
    avec un retrait compensé, les cotes diffèrent volontairement.
    """
    from brick_factory.parts import cad
    from brick_factory.parts.mesh import export_stl, to_mesh

    results = []
    for spec in specs:
        mesh = to_mesh(cad.build(spec, fab), fab)
        result = PartResult(spec, check_mesh(mesh))
        if stl_dir is not None:
            export_stl(mesh, stl_dir / f"{spec.part_id}.stl")
        if library is not None and spec.ldraw_id is not None and fab.is_nominal:
            try:
                theirs = part_extents(library, spec.ldraw_id)
            except LDrawFileNotFoundError:
                result.ldraw_missing = True
            else:
                ours = (
                    float(mesh.extents[0]),
                    float(mesh.extents[1]),
                    float(mesh.extents[2]),
                )
                result.ldraw = compare_extents(
                    spec.part_id,
                    spec.ldraw_id,
                    ours,
                    theirs,
                    any_orientation=spec.family in _ANY_ORIENTATION,
                )
        results.append(result)
    return results
