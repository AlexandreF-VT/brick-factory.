"""Conversion d'une pièce LDraw en maillage imprimable, connecteurs calibrés.

Pour les pièces qui n'ont pas (encore) de modèle paramétrique (plan v3,
section 6.2) : on lit la géométrie LDraw, on **retire** les primitives de
connexion (tenons ``stud.dat``, tubes ``stud4.dat``, plots ``stud3.dat``…)
et on les **remplace** par nos versions, construites avec les cotes nominales
et les décalages de calibration. Ensuite :

- les faces extérieures qui touchent l'enveloppe sont rentrées du jeu de
  0,1 mm par côté (les pièces LDraw sont au pas exact, 8 mm par tenon) ;
- la compensation du retrait est appliquée comme pour les pièces paramétriques.

Les maillages LDraw sont rarement fermés au sens strict (jonctions en T entre
primitives) : le rapport le signale, et Bambu Studio les répare à
l'ouverture. Les connecteurs remplacés sont, eux, des volumes fermés.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from brick_factory.geometry.fabrication import NOMINAL_FAB, FabricationParams
from brick_factory.parts.nominal import NOMINAL, NominalDimensions
from brick_factory.sources.ldraw_geometry import Instance, LDrawLibrary, ldraw_to_mm

if TYPE_CHECKING:
    import numpy as np
    import trimesh

#: Primitives LDraw remplacées, et le connecteur qui les remplace.
CONNECTORS: dict[str, str] = {
    "stud.dat": "stud",
    "stud3.dat": "pin",
    "stud4.dat": "tube",
    "stud4a.dat": "tube",
}

CYLINDER_SECTIONS = 64


@dataclass
class ConversionResult:
    ldraw_id: str
    mesh: trimesh.Trimesh
    connectors: dict[str, int] = field(default_factory=dict)
    watertight: bool = False
    warnings: list[str] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        return {
            "ldraw_id": self.ldraw_id,
            "connectors_replaced": self.connectors,
            "extents_mm": [round(float(v), 3) for v in self.mesh.extents],
            "watertight": self.watertight,
            "warnings": self.warnings,
        }


def _axis_and_span(instance: Instance) -> tuple[np.ndarray, np.ndarray, float, float]:
    """Axe (unitaire, notre repère en mm), point de base, étendue [a, b] le long de l'axe.

    L'axe suit le Y local de la primitive (vers le haut pour un tenon LDraw :
    Y local négatif), et le point de base est l'origine de la primitive.
    """
    import numpy as np

    origin = ldraw_to_mm(instance.matrix[:3, 3].reshape(1, 3))[0]
    tip = ldraw_to_mm((instance.matrix @ np.array([0.0, -1.0, 0.0, 1.0]))[:3].reshape(1, 3))[0]
    axis = tip - origin
    axis = axis / np.linalg.norm(axis)
    points = ldraw_to_mm(instance.triangles.reshape(-1, 3))
    projected = (points - origin) @ axis
    return axis, origin, float(projected.min()), float(projected.max())


def _cylinder(
    radius: float,
    start: np.ndarray,
    axis: np.ndarray,
    length: float,
    inner: float = 0.0,
) -> trimesh.Trimesh:
    import numpy as np
    import trimesh

    if inner > 0:
        mesh = trimesh.creation.annulus(
            r_min=inner, r_max=radius, height=length, sections=CYLINDER_SECTIONS
        )
    else:
        mesh = trimesh.creation.cylinder(radius=radius, height=length, sections=CYLINDER_SECTIONS)
    # Les primitives trimesh sont centrées sur l'origine, axe Z.
    align = trimesh.geometry.align_vectors([0.0, 0.0, 1.0], axis)  # type: ignore[no-untyped-call]
    mesh.apply_transform(align)
    mesh.apply_translation(np.asarray(start) + axis * length / 2)
    result: trimesh.Trimesh = mesh
    return result


def replacement(
    kind: str,
    instance: Instance,
    fab: FabricationParams,
    nominal: NominalDimensions = NOMINAL,
) -> trimesh.Trimesh:
    """Connecteur calibré qui remplace une primitive LDraw."""
    axis, origin, low, high = _axis_and_span(instance)
    off = fab.offsets
    if kind == "stud":
        # Le tenon part de sa base (origine de la primitive) vers l'extérieur.
        radius = (nominal.stud_diameter + off.stud) / 2
        return _cylinder(radius, origin, axis, nominal.stud_height)
    start = origin + axis * low
    length = high - low
    if kind == "tube":
        return _cylinder(
            (nominal.tube_outer_diameter + off.tube) / 2,
            start,
            axis,
            length,
            inner=nominal.tube_inner_diameter / 2,
        )
    if kind == "pin":
        return _cylinder((nominal.pin_diameter + off.pin) / 2, start, axis, length)
    raise ValueError(f"connecteur inconnu : {kind}")


def _inset_outer_faces(mesh: trimesh.Trimesh, gap: float, tolerance: float = 0.05) -> None:
    """Rentre de ``gap`` les sommets posés sur les faces de l'enveloppe en X et Y."""
    vertices = mesh.vertices.copy()
    lo, hi = mesh.bounds
    for axis in (0, 1):
        vertices[vertices[:, axis] > hi[axis] - tolerance, axis] -= gap
        vertices[vertices[:, axis] < lo[axis] + tolerance, axis] += gap
    mesh.vertices = vertices


def convert(
    library: LDrawLibrary,
    ldraw_id: str,
    fab: FabricationParams = NOMINAL_FAB,
    nominal: NominalDimensions = NOMINAL,
) -> ConversionResult:
    """Convertit une pièce LDraw en maillage (mm, Z vers le haut, dessous en Z = 0)."""
    import numpy as np
    import trimesh

    name = ldraw_id if ldraw_id.lower().endswith(".dat") else f"{ldraw_id}.dat"
    instances: list[Instance] = []
    tris = library.triangles(name, intercept=frozenset(CONNECTORS), instances=instances)
    if tris.size == 0 and not instances:
        raise ValueError(f"pièce LDraw sans géométrie : {ldraw_id}")
    tris_mm = ldraw_to_mm(tris)
    body = trimesh.Trimesh(
        vertices=tris_mm.reshape(-1, 3), faces=np.arange(len(tris_mm) * 3).reshape(-1, 3)
    )
    body.merge_vertices(digits_vertex=3)
    body.update_faces(body.nondegenerate_faces())
    body.update_faces(body.unique_faces())
    body.remove_unreferenced_vertices()
    # Les fichiers LDraw ne sont pas tous orientés (BFC) : on réoriente les faces.
    trimesh.repair.fix_normals(body)  # type: ignore[no-untyped-call]
    if body.is_watertight and body.volume < 0:
        body.invert()
    _inset_outer_faces(body, nominal.gap_per_side)

    result = ConversionResult(ldraw_id, body)
    parts = [body]
    for instance in instances:
        kind = CONNECTORS[instance.name]
        parts.append(replacement(kind, instance, fab, nominal))
        result.connectors[kind] = result.connectors.get(kind, 0) + 1
    from brick_factory.parts.mesh import union

    try:
        mesh = union(parts)
    except ValueError:
        # Corps LDraw non fermé : les volumes se recouvrent, le trancheur les fusionne.
        mesh = trimesh.util.concatenate(parts)  # type: ignore[assignment]
    mesh.apply_translation([0.0, 0.0, -mesh.bounds[0][2]])
    if fab.xy_scale != 1.0 or fab.z_scale != 1.0:
        mesh.apply_scale([fab.xy_scale, fab.xy_scale, fab.z_scale])  # type: ignore[no-untyped-call]
    result.mesh = mesh
    result.watertight = bool(mesh.is_watertight)
    if not result.watertight:
        result.warnings.append(
            "géométrie LDraw non fermée au sens strict : Bambu Studio la répare à l'ouverture"
        )
    if not result.connectors:
        result.warnings.append("aucun connecteur standard trouvé : géométrie LDraw telle quelle")
    return result
