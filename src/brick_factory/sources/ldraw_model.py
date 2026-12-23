"""Lecture d'un modèle LDraw complet (.ldr, .mpd de l'OMR) vers notre modèle en briques.

Chaque pièce garde sa position et son orientation exactes. Celles qui sont droites
sont exprimées dans notre grille (tenons, plaques), donc modifiables par Claude ;
les autres gardent leur matrice LDraw.

- Les sous-modèles sont dépliés. Leurs étapes viennent juste avant celle où on les
  pose, comme dans une notice : on construit le sous-ensemble, puis on l'ajoute.
- Une pièce embarquée dans le fichier (``.dat``) reste une pièce, dessinée depuis le
  modèle. Un tuyau ou un câble généré par LDCad, ou une courroie dessinée à la main,
  compte pour une seule pièce, souple.
- Une pièce renommée par LDraw (« ~Moved to ») prend son nouveau numéro.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, cast

from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.parts.colors import Color, nearest_color, resolve_color
from brick_factory.parts.placement import (
    GRID_TOLERANCE,
    PLATE_LDU,
    STUD_LDU,
    Quarter,
    ResolvedPart,
    Transform,
    bounds,
    ldraw_line,
    library_part,
    on_grid,
    placed_size,
    resolve_part,
)
from brick_factory.project.model import MAX_BRICKS, BrickModel, PlacedBrick, used_files
from brick_factory.sources.ldraw_geometry import LDrawLibrary, OverlayLibrary
from brick_factory.sources.ldraw_text import (
    ORG_HEADER,
    as_part,
    normalize,
    references,
    split_sections,
)

if TYPE_CHECKING:
    import numpy as np

_PART_TYPES = ("part", "shortcut", "primitive")
_MOVED = "~moved to"
_MAX_DEPTH = 64
#: Maillon de ficelle, de tuyau ou de chaîne dessiné par l'outil LSynth.
_SEGMENT = re.compile(r"(?:.* - )?ls\d\d\w*\.dat")
_SEGMENT_REF = re.compile(r"\bls\d\d\w*\.dat", re.IGNORECASE)


@dataclass
class ImportedModel:
    model: BrickModel
    warnings: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    """Numéros absents de la bibliothèque LDraw : posés, mais ni dessinés ni mesurés."""


def _is_flexible(name: str, text: str, library: LDrawLibrary) -> bool:
    """Tuyau généré par LDCad, ou forme dessinée dans le modèle avec des primitives."""
    if "!LDCAD CONTENT" in text:
        return True
    shapes = references(text)
    return bool(shapes) and not _is_part(name, text) and all(map(library.is_primitive, shapes))


def _join_segments(sections: dict[str, str]) -> dict[str, str]:
    """Réunit les maillons qui se suivent en une pièce souple ; rend les pièces créées.

    Une ficelle dessinée par LSynth compte jusqu'à des milliers de maillons, pour une seule
    pièce dans la boîte.
    """

    def is_segment(line: str) -> bool:
        fields = line.split(maxsplit=14)
        if len(fields) < 15 or fields[0] != "1":
            return False
        ref = normalize(fields[14])
        title = sections.get(ref, "").partition("\n")[0].lower()
        return bool(_SEGMENT.fullmatch(ref)) or "lsynth" in title

    made: dict[str, str] = {}
    for name, body in list(sections.items()):
        if not ("lsynth" in body.lower() or _SEGMENT_REF.search(body)) or _is_part(name, body):
            continue
        lines: list[str] = []
        run: list[str] = []
        group = ""
        for line in body.splitlines():
            if is_segment(line):
                run.append(line)
                continue
            # MLCad répète le nom du groupe avant chaque maillon : seul un autre nom sépare.
            same = line == group or not line.strip()
            if line.startswith("0 MLCAD BTG"):
                group = line
            if run and not same:
                lines.append(_as_one(name, run, made))
                run = []
            lines.append(line)
        if run:
            lines.append(_as_one(name, run, made))
        sections[name] = "\n".join(lines)
    sections.update(made)
    return made


def _as_one(name: str, run: list[str], made: dict[str, str]) -> str:
    if len(run) == 1:
        return run[0]
    color = run[0].split(maxsplit=2)[1]
    file_name = f"{name.rsplit('.', 1)[0]} - souple {len(made) + 1}.ldr"
    inside = [line.split(maxsplit=2) for line in run]
    made[file_name] = "0 Pièce souple\n" + "\n".join(
        f"1 {'16' if own == color else own} {rest}" for _, own, rest in inside
    )
    return f"1 {color} 0 0 0 1 0 0 0 1 0 0 0 1 {file_name}"


def _is_part(name: str, text: str) -> bool:
    if name.endswith(".dat"):
        return True
    header = ORG_HEADER.search(text)
    return header is not None and any(kind in header[1].lower() for kind in _PART_TYPES)


def _matrix(values: list[float]) -> np.ndarray:
    import numpy as np

    result = np.eye(4)
    result[:3, 3] = values[:3]
    result[:3, :3] = np.array(values[3:]).reshape(3, 3)
    return result


def _transform(matrix: np.ndarray) -> Transform:
    values = (*matrix[:3, 3], *matrix[:3, :3].reshape(-1))
    return cast(Transform, tuple(float(v) for v in values))


class _Reader:
    def __init__(self, text: str, library: LDrawLibrary) -> None:
        self.sections = split_sections(text)
        self.root = next(iter(self.sections))
        joined = _join_segments(self.sections)
        self.files: dict[str, str] = {}
        """Pièces embarquées, sous leur nom de fichier ``.dat``."""
        self.leaves: dict[str, str] = {}
        """Nom cité dans le modèle → nom de fichier de la pièce embarquée."""
        self.flexible: set[str] = set()
        for name, body in self.sections.items():
            if name == self.root:
                continue
            flexible = name in joined or _is_flexible(name, body, library)
            if flexible or _is_part(name, body):
                file_name = name.rsplit(".", 1)[0] + ".dat"
                if flexible:
                    self.flexible.add(file_name)
                self.leaves[name] = file_name
                self.files[file_name] = as_part(body)
        self.library = OverlayLibrary(library, self.files)
        self.step = 0
        self.unreadable = 0

    def pieces(
        self, name: str, matrix: np.ndarray, color: str, path: tuple[str, ...] = ()
    ) -> Iterator[tuple[str, str, np.ndarray, int]]:
        """(pièce, couleur, matrice, étape) de chaque pièce, sous-modèles dépliés."""
        if name in path or len(path) > _MAX_DEPTH:
            raise BrickFactoryError(f"sous-modèles en boucle : {' → '.join((*path, name))}")
        for group in self._steps(self.sections[name]):
            direct = []
            for ref, own_color, local in group:
                shade = color if own_color == "16" else own_color
                placed = matrix @ local
                if ref in self.sections and ref not in self.leaves:
                    yield from self.pieces(ref, placed, shade, (*path, name))
                else:
                    direct.append((ref, shade, placed))
            if direct:
                self.step += 1
                for ref, shade, placed in direct:
                    yield self.leaves.get(ref, ref), shade, placed, self.step

    def _steps(self, text: str) -> Iterator[list[tuple[str, str, np.ndarray]]]:
        """Lignes de pièces groupées par étape (``0 STEP``, ``0 ROTSTEP``)."""
        group: list[tuple[str, str, np.ndarray]] = []
        for line in text.splitlines():
            fields = line.split(maxsplit=14)
            if len(fields) > 1 and fields[0] == "0" and fields[1].upper() in ("STEP", "ROTSTEP"):
                yield group
                group = []
            elif fields and fields[0] == "1":
                try:
                    values = [float(v) for v in fields[2:14]]
                    group.append((normalize(fields[14]), fields[1], _matrix(values)))
                except (ValueError, IndexError):
                    self.unreadable += 1
        yield group

    def follow_moves(self, name: str, matrix: np.ndarray) -> tuple[str, np.ndarray]:
        """Suit « ~Moved to » jusqu'au numéro actuel, avec la rotation éventuelle."""
        for _ in range(_MAX_DEPTH):
            if not self.library.has(name):
                break
            text = self.library.text(name)
            title = text.partition("\n")[0].removeprefix("0").strip().lower()
            targets = references(text)
            if not title.startswith(_MOVED) or len(targets) != 1:
                break
            line = next(ln for ln in text.splitlines() if ln.split(maxsplit=1)[:1] == ["1"])
            matrix = matrix @ _matrix([float(v) for v in line.split()[2:14]])
            name = targets[0]
        return name, matrix


def read_model(text: str, title: str, library: LDrawLibrary) -> ImportedModel:
    """Convertit un fichier LDraw en modèle. Lève :class:`BrickFactoryError` s'il est vide."""
    import numpy as np

    reader = _Reader(text, library)
    root: Path = library.root
    result = ImportedModel(BrickModel(title=title, bricks=[]))
    parts: dict[str, ResolvedPart | None] = {}
    colors: dict[str, Color] = {}
    bricks: list[PlacedBrick] = []
    for ref, shade, matrix, step in reader.pieces(reader.root, np.eye(4), "16"):
        if len(bricks) >= MAX_BRICKS:
            raise BrickFactoryError(f"modèle trop grand : plus de {MAX_BRICKS} pièces")
        name, matrix = reader.follow_moves(ref, matrix)
        if name not in parts:
            parts[name] = _find(name, reader)
        if shade not in colors:
            colors[shade] = _color(shade, root, result.warnings)
        bricks.append(_place(name, parts[name], colors[shade], _transform(matrix), step, reader))
    if not bricks:
        raise BrickFactoryError("aucune pièce lisible : ce n'est pas un modèle LDraw (.ldr, .mpd)")
    if reader.unreadable:
        result.warnings.append(f"{reader.unreadable} ligne(s) illisible(s) ignorée(s)")
    result.missing = sorted(name.removesuffix(".dat") for name, part in parts.items() if not part)
    if result.missing:
        result.warnings.append(
            "absentes de la bibliothèque LDraw, non dessinées : " + ", ".join(result.missing)
        )
    result.model.bricks = bricks
    result.model.embedded = used_files(bricks, reader.files)
    return result


def _find(name: str, reader: _Reader) -> ResolvedPart | None:
    if not reader.library.has(name):
        return None
    ldraw_id = name.removesuffix(".dat")
    try:
        part = resolve_part(ldraw_id, reader.library)
        # Le catalogue ne doit pas remplacer la pièce du modèle par une voisine.
        return part if part.ldraw_id == ldraw_id else library_part(ldraw_id, reader.library)
    except NotFoundError:  # fichier sans géométrie
        return None


def _color(shade: str, root: Path, warnings: list[str]) -> Color:
    direct = re.fullmatch(r"(?:0x|#)[0-9a-f]?([0-9a-f]{6})", shade.lower())
    if direct:
        color = nearest_color(f"#{direct[1]}")
        warnings.append(f"couleur directe {shade} remplacée par la plus proche : {color.name}")
        return color
    try:
        return resolve_color(shade, root)
    except NotFoundError:
        color = resolve_color(71, root)
        if shade == "16":
            warnings.append(f"pièces sans couleur dans le modèle : posées en {color.name}")
        else:
            warnings.append(f"code couleur inconnu {shade} : posé en {color.name}")
        return color


def _place(
    name: str,
    part: ResolvedPart | None,
    color: Color,
    transform: Transform,
    step: int,
    reader: _Reader,
) -> PlacedBrick:
    ldraw_id = name.removesuffix(".dat")
    x, y, z = transform[0] / STUD_LDU, transform[2] / STUD_LDU, -transform[1] / PLATE_LDU
    size, exact = (1.0, 1.0), None
    if part is not None:
        exact = None if name in reader.files else _grid(part, transform)
        x, y, z, size = bounds(reader.library, ldraw_id, transform)
    if exact is not None and part is not None:
        x, y, z, rot = exact
        size = placed_size(part.alignment, rot)
    return PlacedBrick(
        part=part.part_id if part else f"ldraw_{ldraw_id}",
        ldraw_id=ldraw_id,
        name=part.name if part else ldraw_id,
        color_code=color.code,
        color_name=color.name,
        color_value=color.value,
        x=round(x, 4) + 0.0,
        y=round(y, 4) + 0.0,
        z=round(z, 4) + 0.0,
        rot=exact[3] if exact else 0,
        size=size,
        step=step,
        transform=None if exact else transform,
        flexible=name in reader.flexible,
    )


def _grid(part: ResolvedPart, transform: Transform) -> tuple[float, float, float, Quarter] | None:
    """Position sur la grille, seulement si elle redonne exactement la ligne d'origine."""
    found = on_grid(part.alignment, transform)
    if found is None:
        return None
    x, y, z, rot = found
    again = [float(v) for v in ldraw_line(part, 0, x, y, z, rot).split()[2:5]]
    exact = all(abs(a - b) <= GRID_TOLERANCE for a, b in zip(again, transform[:3], strict=True))
    return found if exact else None
