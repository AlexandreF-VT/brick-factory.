"""Point d'entrée unique : produire le maillage imprimable de n'importe quelle pièce.

1. Si la pièce a un modèle paramétrique (catalogue), on l'utilise.
2. Sinon, si la bibliothèque LDraw est installée, on convertit la pièce LDraw
   et on remplace ses connecteurs par les versions calibrées.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from brick_factory.geometry.fabrication import FabricationParams
from brick_factory.sources.ldraw_geometry import LDrawLibrary

if TYPE_CHECKING:
    import trimesh


class PartNotFoundError(KeyError):
    pass


@dataclass
class BuiltPart:
    part_id: str
    name: str
    mesh: trimesh.Trimesh
    method: str
    """``parametric`` ou ``ldraw``."""
    warnings: list[str] = field(default_factory=list)


def build_part(
    part: str,
    fab: FabricationParams,
    library: LDrawLibrary | None = None,
    *,
    prefer_ldraw: bool = False,
) -> BuiltPart:
    """Maillage d'une pièce, par identifiant interne (``brick_2x4``) ou numéro LDraw."""
    from brick_factory.parts import cad
    from brick_factory.parts.catalog import get
    from brick_factory.parts.mesh import to_mesh

    try:
        spec = get(part)
    except KeyError:
        spec = None
    if spec is not None and not (prefer_ldraw and library is not None and spec.ldraw_id):
        mesh = to_mesh(cad.build(spec, fab), fab)
        return BuiltPart(spec.part_id, spec.display_name, mesh, "parametric")
    if library is None:
        raise PartNotFoundError(
            f"pièce inconnue du catalogue : {part} (installer LDraw : uv run bf setup ldraw)"
        )
    from brick_factory.sources.ldraw_convert import convert
    from brick_factory.sources.ldraw_geometry import LDrawFileNotFoundError

    ldraw_id = spec.ldraw_id if spec is not None and spec.ldraw_id else part
    ldraw_id = ldraw_id.removesuffix(".dat")
    try:
        result = convert(library, ldraw_id, fab)
    except LDrawFileNotFoundError as error:
        raise PartNotFoundError(f"pièce inconnue : {part}") from error
    title = library.title(ldraw_id) or ldraw_id
    return BuiltPart(f"ldraw_{ldraw_id}", title, result.mesh, "ldraw", result.warnings)
