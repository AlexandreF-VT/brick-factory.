"""Passage CadQuery → maillage (trimesh) et exports STL / 3MF.

C'est ici qu'est appliquée la compensation du retrait de l'ABS (mise à
l'échelle XY et Z autour de l'origine), pour que la géométrie CAO reste
nominale + décalages.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from brick_factory.geometry.fabrication import NOMINAL_FAB, FabricationParams

if TYPE_CHECKING:
    import trimesh

#: Tolérance de tessellation (mm) : fine, les tenons doivent rester bien ronds.
LINEAR_TOLERANCE = 0.01
ANGULAR_TOLERANCE = 0.1


def to_mesh(shape: Any, fab: FabricationParams = NOMINAL_FAB) -> trimesh.Trimesh:
    """Tessellise une pièce CadQuery et applique la compensation de retrait."""
    import numpy as np
    import trimesh

    solid = shape.val() if hasattr(shape, "val") else shape
    vertices, triangles = solid.tessellate(LINEAR_TOLERANCE, ANGULAR_TOLERANCE)
    mesh = trimesh.Trimesh(
        vertices=np.array([v.toTuple() for v in vertices], dtype=float),
        faces=np.array(triangles, dtype=np.int64),
        process=True,
    )
    mesh.merge_vertices()
    if fab.xy_scale != 1.0 or fab.z_scale != 1.0:
        mesh.apply_scale([fab.xy_scale, fab.xy_scale, fab.z_scale])  # type: ignore[no-untyped-call]
    return mesh


def export_stl(mesh: trimesh.Trimesh, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    mesh.export(path, file_type="stl")
    return path


_CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
 <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
 <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>
</Types>
"""
_RELS = """<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
 <Relationship Target="/3D/3dmodel.model" Id="rel0"
  Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>
</Relationships>
"""


def export_3mf(objects: Sequence[tuple[str, trimesh.Trimesh]], path: Path) -> Path:
    """Écrit un 3MF (cœur de la spécification 3MF) à plusieurs objets nommés.

    Les maillages sont écrits tels quels, déjà placés sur le plateau ; Bambu
    Studio les ouvre comme autant d'objets séparés. Écrit par nous (zip + XML)
    pour éviter une dépendance de plus.
    """
    import zipfile
    from xml.sax.saxutils import quoteattr

    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<model unit="millimeter" xml:lang="fr-FR" '
        'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">\n'
        '<metadata name="Application">Brick Factory</metadata>\n<resources>\n'
    ]
    for index, (name, mesh) in enumerate(objects, start=1):
        vertices = "".join(
            f'<vertex x="{x:.5f}" y="{y:.5f}" z="{z:.5f}"/>' for x, y, z in mesh.vertices
        )
        triangles = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in mesh.faces)
        parts.append(
            f'<object id="{index}" name={quoteattr(name)} type="model"><mesh>'
            f"<vertices>{vertices}</vertices><triangles>{triangles}</triangles>"
            "</mesh></object>\n"
        )
    parts.append("</resources>\n<build>\n")
    parts.extend(f'<item objectid="{i}"/>\n' for i in range(1, len(objects) + 1))
    parts.append("</build>\n</model>\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", _CONTENT_TYPES)
        archive.writestr("_rels/.rels", _RELS)
        archive.writestr("3D/3dmodel.model", "".join(parts))
    return path


def _manifold(mesh: trimesh.Trimesh) -> Any:
    import manifold3d
    import numpy as np

    if not mesh.is_watertight:
        raise ValueError("opération impossible : maillage non fermé")
    data = manifold3d.Mesh(
        vert_properties=np.asarray(mesh.vertices, dtype=np.float32),
        tri_verts=np.asarray(mesh.faces, dtype=np.uint32),
    )
    data.merge()
    try:
        return manifold3d.Manifold(data)
    except Exception as error:  # manifold3d lève ManifoldError
        raise ValueError(f"opération impossible : {error}") from error


def _trimesh(solid: Any) -> trimesh.Trimesh:
    import numpy as np
    import trimesh

    out = solid.to_mesh()
    return trimesh.Trimesh(
        vertices=np.asarray(out.vert_properties)[:, :3], faces=np.asarray(out.tri_verts)
    )


def union(meshes: Sequence[trimesh.Trimesh]) -> trimesh.Trimesh:
    """Union booléenne de maillages fermés (manifold3d). Lève ValueError sinon."""
    result: Any = None
    for mesh in meshes:
        solid = _manifold(mesh)
        result = solid if result is None else result + solid
    if result is None:
        raise ValueError("rien à unir")
    return _trimesh(result)


def subtract(mesh: trimesh.Trimesh, holes: Sequence[trimesh.Trimesh]) -> trimesh.Trimesh:
    """Retire ``holes`` d'un maillage fermé ; le résultat est vide si tout est retiré."""
    result = _manifold(mesh)
    for hole in holes:
        result = result - _manifold(hole)
    return _trimesh(result)
