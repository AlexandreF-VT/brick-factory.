"""Lecture et écriture d'un plateau au format 3MF.

Chaque sorte de pièce n'est écrite qu'une fois, puis posée autant de fois qu'il faut : le
fichier reste petit et la découpe va plus vite. La visionneuse relit ce même fichier, pour
montrer ce qui sera réellement imprimé.
"""

from __future__ import annotations

import base64
import zipfile
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any
from xml.sax.saxutils import quoteattr

from brick_factory.errors import BrickFactoryError
from brick_factory.parts.mesh import _CONTENT_TYPES, _RELS

if TYPE_CHECKING:
    from brick_factory.fabrication.meshes import PrintablePart

_NS = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"


@lru_cache(maxsize=256)
def _mesh_text(part: PrintablePart) -> str:
    """Maillage en XML, écrit une fois par pièce : la même sert souvent sur tous les plateaux."""
    text = ["<mesh><vertices>"]
    text += [f'<vertex x="{x:.4f}" y="{y:.4f}" z="{z:.4f}"/>' for x, y, z in part.vertices.tolist()]
    text.append("</vertices><triangles>")
    text += [f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in part.faces.tolist()]
    text.append("</triangles></mesh>")
    return "".join(text)


def write_plate(placed: Sequence[tuple[PrintablePart, str, float, float]], path: Path) -> Path:
    """``placed`` : pièce, nom, puis centre en X et Y sur le plateau (mm)."""
    kinds: dict[str, tuple[int, PrintablePart, str]] = {}
    for part, name, _, _ in placed:
        kinds.setdefault(part.ldraw_id, (len(kinds) + 1, part, name))
    text = [
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<model unit="millimeter" xml:lang="fr-FR" '
        'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">\n'
        '<metadata name="Application">Brick Factory</metadata>\n<resources>\n'
    ]
    for number, part, name in kinds.values():
        text.append(f'<object id="{number}" name={quoteattr(name)} type="model">')
        text += [_mesh_text(part), "</object>\n"]
    text.append("</resources>\n<build>\n")
    for part, _, x, y in placed:
        place = f"1 0 0 0 1 0 0 0 1 {x:.4f} {y:.4f} 0"
        text.append(f'<item objectid="{kinds[part.ldraw_id][0]}" transform="{place}"/>\n')
    text.append("</build>\n</model>\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        # Date fixe : le même plateau donne le même fichier, donc la même empreinte.
        for name, content in (
            ("[Content_Types].xml", _CONTENT_TYPES),
            ("_rels/.rels", _RELS),
            ("3D/3dmodel.model", "".join(text)),
        ):
            entry = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(entry, content)
    return path


def read_plate(path: Path) -> dict[str, Any]:
    """Maillages et positions d'un de nos plateaux, pour la visionneuse."""
    from xml.etree import ElementTree

    import numpy as np

    try:
        with zipfile.ZipFile(path) as archive:
            root = ElementTree.fromstring(archive.read("3D/3dmodel.model"))
    except (OSError, KeyError, zipfile.BadZipFile, ElementTree.ParseError) as error:
        raise BrickFactoryError(f"plateau illisible : {path.name}") from error

    def packed(values: list[Any], dtype: str) -> str:
        return base64.b64encode(np.array(values, dtype=dtype).tobytes()).decode("ascii")

    kinds: list[dict[str, str]] = []
    rank: dict[str | None, int] = {}
    for node in root.iter(f"{_NS}object"):
        rank[node.get("id")] = len(kinds)
        points = [[float(v.get(a, 0)) for a in "xyz"] for v in node.iter(f"{_NS}vertex")]
        faces = [
            [int(t.get(a, 0)) for a in ("v1", "v2", "v3")] for t in node.iter(f"{_NS}triangle")
        ]
        kinds.append(
            {
                "name": node.get("name", ""),
                "vertices": packed(points, "<f4"),
                "faces": packed(faces, "<u4"),
            }
        )
    places = [
        [rank[item.get("objectid")], *(float(v) for v in item.get("transform", "").split()[9:11])]
        for item in root.iter(f"{_NS}item")
    ]
    return {"kinds": kinds, "places": places}
