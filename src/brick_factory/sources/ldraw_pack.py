"""Fichier LDraw autonome pour la visionneuse.

LDrawLoader (three.js) sait lire un modèle qui contient toutes ses pièces
(blocs ``0 FILE``). On rassemble donc ici, en un seul texte, le modèle, les
couleurs et chaque sous-fichier utile de la bibliothèque : la visionneuse ne
fait qu'une requête. Une pièce du catalogue absente de la bibliothèque (ou
quand celle-ci n'est pas installée) est dessinée depuis notre modèle CadQuery.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from brick_factory.parts.colors import palette
from brick_factory.parts.nominal import LDU_MM
from brick_factory.parts.placement import QUARTERS, STUD_LDU, alignment, resolve_part
from brick_factory.parts.spec import Family
from brick_factory.sources.ldraw_geometry import LDrawFileNotFoundError, LDrawLibrary
from brick_factory.sources.ldraw_text import ORG_HEADER, as_part, references, split_sections

#: Arêtes dessinées entre deux faces qui font un angle supérieur à (radians).
EDGE_ANGLE = 0.6
#: Types que LDrawLoader fond dans leur parent, même posés seuls dans un modèle.
_NOT_ALONE = ("subpart", "unofficial_subpart", "primitive", "unofficial_primitive")


@dataclass
class PackedModel:
    text: str
    warnings: list[str] = field(default_factory=list)


def _embedded_name(name: str) -> str:
    """Nom sous lequel LDrawLoader cherche un sous-fichier : il préfixe ces deux dossiers."""
    if name.startswith("s/"):
        return f"parts/{name}"
    return f"p/{name}" if name.startswith("48/") else name


def _useful(line: str) -> bool:
    """Garde la géométrie, le type de fichier et l'orientation des faces."""
    if line.startswith("0"):
        return line[1:].split(maxsplit=1)[:1] in (["BFC"], ["!LDRAW_ORG"], ["STEP"])
    return bool(line)


@lru_cache(maxsize=128)
def parametric_dat(ldraw_id: str) -> str:
    """Pièce du catalogue au format LDraw, tessellée depuis son modèle CadQuery."""
    import numpy as np

    from brick_factory.geometry.fabrication import NOMINAL_FAB
    from brick_factory.parts import cad
    from brick_factory.parts.mesh import to_mesh

    part = resolve_part(ldraw_id)
    assert part.spec is not None
    mesh = to_mesh(cad.build(part.spec, NOMINAL_FAB), NOMINAL_FAB)
    align = alignment(part.spec)
    points = np.asarray(mesh.vertices, dtype=float) / LDU_MM
    if part.spec.family is Family.TECHNIC_PIN:  # imprimé debout, posé couché
        points = points[:, [0, 2, 1]] * np.array([1.0, 1.0, -1.0])
        points[:, 1] -= (points[:, 1].min() + points[:, 1].max()) / 2
        points[:, 2] -= points[:, 2].min()
    if part.spec.family in (Family.TECHNIC_AXLE, Family.TECHNIC_PIN):
        middle = (points[:, 2].min() + points[:, 2].max()) / 2
        points[:, 2] += align.bottom - middle
    # Inverse du placement : emprise → origine et orientation de la pièce LDraw.
    plan = points[:, :2] - np.array([align.origin_x, align.origin_y]) * STUD_LDU
    c, s = QUARTERS[-align.quarter % 4]
    local = np.column_stack(
        [
            c * plan[:, 0] - s * plan[:, 1],
            align.bottom - points[:, 2],
            s * plan[:, 0] + c * plan[:, 1],
        ]
    )
    texts = [" ".join(f"{v + 0.0:.3f}" for v in p) for p in local]
    lines = [f"0 {part.name}", "0 !LDRAW_ORG Unofficial_Part", "0 BFC CERTIFY CCW"]
    lines += [f"3 16 {texts[a]} {texts[b]} {texts[c]}" for a, b, c in mesh.faces]
    sharp = mesh.face_adjacency_edges[mesh.face_adjacency_angles > EDGE_ANGLE]
    lines += [f"2 24 {texts[a]} {texts[b]}" for a, b in sharp]
    return "\n".join(lines) + "\n"


def pack(model: str, library: LDrawLibrary | None = None, root: Path | None = None) -> PackedModel:
    """Modèle LDraw complet : couleurs, puis toutes les pièces dont il a besoin.

    Le modèle peut apporter ses propres pièces (blocs ``0 FILE`` d'un set importé).
    """
    result = PackedModel("")
    colors = [color.ldraw_line for color in palette(root).values()]
    sections = split_sections(model)
    main = sections.pop(next(iter(sections)))
    blocks = ["\n".join(["0 FILE model.ldr", *colors, main.strip()])]
    queue = references(main)
    top_level = set(queue)
    done: set[str] = set()
    while queue:
        name = queue.pop()
        if name in done:
            continue
        done.add(name)
        text = sections.get(name)
        if text is None:
            text = _file_text(name, library, name in top_level, result.warnings)
        header = ORG_HEADER.search(text)
        if name in top_level and header and header[1].lower().startswith(_NOT_ALONE):
            text = as_part(text)
        lines = [line for raw in text.splitlines() if _useful(line := raw.strip())]
        blocks.append("\n".join([f"0 FILE {_embedded_name(name)}", *lines]))
        queue += references("\n".join(lines))
    result.text = "\n".join(blocks) + "\n"
    return result


def _file_text(name: str, library: LDrawLibrary | None, is_part: bool, warnings: list[str]) -> str:
    if library is not None:
        try:
            return library.text(name)
        except LDrawFileNotFoundError:
            pass
    if is_part:
        try:
            return parametric_dat(name.removesuffix(".dat"))
        except ImportError:
            warnings.append(
                f"{name} non dessinée : installer LDraw (uv run bf setup ldraw) ou CadQuery"
            )
        except Exception as error:
            warnings.append(f"{name} non dessinée : {error}")
    else:
        warnings.append(f"sous-fichier LDraw introuvable : {name}")
    # Fichier vide : la visionneuse affiche le reste du modèle.
    return "0 !LDRAW_ORG Unofficial_Part\n" if is_part else "0 !LDRAW_ORG Unofficial_Primitive\n"
