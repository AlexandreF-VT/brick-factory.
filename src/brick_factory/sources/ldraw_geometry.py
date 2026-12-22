"""Lecture de la géométrie d'une pièce LDraw (.dat) et comparaison avec nos pièces.

Lecteur minimal écrit par nous : il suit les sous-fichiers (lignes de type 1,
avec leur matrice de transformation) et rassemble les triangles et
quadrilatères (types 3 et 4) ; les lignes, commentaires et méta-commandes sont
ignorés. Il suffit pour mesurer l'encombrement d'une pièce et pour la
convertir en maillage d'aperçu. (La conversion de production, avec
remplacement des connecteurs, viendra de ldr_tools dans une étape suivante.)

Repère LDraw : Y vers le bas, unité 1 LDU = 0,4 mm, origine en haut de la
pièce. On convertit vers notre repère : X → X, −Y → Z, Z → Y, en mm.
Les pièces LDraw n'ont pas le jeu de 0,1 mm par côté : leur encombrement est
celui du pas exact (32 mm pour une 2×4), contre 31,8 mm pour la nôtre.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

from brick_factory.parts.nominal import LDU_MM, NOMINAL

if TYPE_CHECKING:
    import numpy as np
    import trimesh

#: Sous-dossiers où LDraw cherche un fichier référencé.
SEARCH_DIRS = ("parts", "p", "parts/s", "p/48", "p/8", "models")
#: Écart toléré entre notre encombrement (+ jeu) et celui de LDraw, en mm.
#: Couvre la hauteur de tenon (1,7 chez nous, 1,6 dans LDraw) et les petits détails.
COMPARE_TOLERANCE = 0.35


class LDrawFileNotFoundError(FileNotFoundError):
    pass


@dataclass
class Instance:
    """Occurrence d'un sous-fichier intercepté (un tenon, un tube…), repère LDraw."""

    name: str
    matrix: np.ndarray
    """Matrice 4 × 4 de l'occurrence dans le repère de la pièce (LDU)."""
    triangles: np.ndarray


class LDrawLibrary:
    """Accès aux fichiers d'une bibliothèque LDraw (dossier contenant ``parts/`` et ``p/``)."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._index: dict[str, Path] | None = None
        self._cache: dict[str, list[tuple[Any, ...]]] = {}

    def _build_index(self) -> dict[str, Path]:
        index: dict[str, Path] = {}
        for sub in SEARCH_DIRS:
            folder = self.root / sub
            if not folder.is_dir():
                continue
            for path in folder.iterdir():
                if path.is_file():
                    key = f"{sub}/{path.name}".lower()
                    index.setdefault(key, path)
        return index

    def find(self, name: str) -> Path:
        """Chemin d'un fichier référencé (``stud.dat``, ``s\\3001s01.dat``…)."""
        if self._index is None:
            self._index = self._build_index()
        name = name.strip().replace("\\", "/").lower()
        for sub in SEARCH_DIRS:
            path = self._index.get(f"{sub}/{name}")
            if path is not None:
                return path
        raise LDrawFileNotFoundError(f"fichier LDraw introuvable : {name}")

    def title(self, ldraw_id: str) -> str | None:
        """Titre d'une pièce (première ligne du fichier), ex. « Brick  2 x  4 »."""
        try:
            path = self.find(_dat_name(ldraw_id))
        except LDrawFileNotFoundError:
            return None
        with path.open(encoding="utf-8", errors="replace") as handle:
            first = handle.readline().strip()
        return " ".join(first.removeprefix("0").split()) or None

    def _parse(self, name: str) -> list[tuple[Any, ...]]:
        key = name.strip().replace("\\", "/").lower()
        if key in self._cache:
            return self._cache[key]
        items: list[tuple[Any, ...]] = []
        text = self.find(name).read_text(encoding="utf-8", errors="replace")
        for line in text.splitlines():
            fields = line.split()
            if not fields:
                continue
            kind = fields[0]
            if kind == "1" and len(fields) >= 15:
                values = [float(v) for v in fields[2:14]]
                items.append(("ref", values, " ".join(fields[14:])))
            elif kind == "3" and len(fields) >= 11:
                items.append(("tri", [float(v) for v in fields[2:11]]))
            elif kind == "4" and len(fields) >= 14:
                items.append(("quad", [float(v) for v in fields[2:14]]))
        self._cache[key] = items
        return items

    def triangles(
        self,
        name: str,
        intercept: frozenset[str] = frozenset(),
        instances: list[Instance] | None = None,
    ) -> np.ndarray:
        """Triangles de la pièce, en LDU dans le repère LDraw (tableau n × 3 × 3).

        Les sous-fichiers dont le nom est dans ``intercept`` (ex. ``stud.dat``)
        ne sont pas ajoutés aux triangles : chaque occurrence est rangée dans
        ``instances`` avec sa matrice et ses propres triangles.
        """
        import numpy as np

        out: list[np.ndarray] = []
        self._collect(name, np.eye(4), out, 0, intercept, instances)
        if not out:
            return np.zeros((0, 3, 3))
        return np.concatenate(out, axis=0)

    def _collect(
        self,
        name: str,
        matrix: np.ndarray,
        out: list[np.ndarray],
        depth: int,
        intercept: frozenset[str] = frozenset(),
        instances: list[Instance] | None = None,
    ) -> None:
        import numpy as np

        if depth > 32:
            raise RecursionError(f"références LDraw trop profondes : {name}")
        tris: list[list[float]] = []
        for item in self._parse(name):
            if item[0] == "ref":
                x, y, z, a, b, c, d, e, f, g, h, i = item[1]
                local = np.array(
                    [[a, b, c, x], [d, e, f, y], [g, h, i, z], [0, 0, 0, 1]], dtype=float
                )
                child = matrix @ local
                key = item[2].strip().replace("\\", "/").lower()
                try:
                    if key in intercept:
                        own: list[np.ndarray] = []
                        self._collect(item[2], child, own, depth + 1)
                        if instances is not None:
                            found = np.concatenate(own) if own else np.zeros((0, 3, 3))
                            instances.append(Instance(key, child, found))
                        continue
                    self._collect(item[2], child, out, depth + 1, intercept, instances)
                except LDrawFileNotFoundError:
                    continue
            elif item[0] == "tri":
                tris.append(item[1])
            else:
                v = item[1]
                tris.append(v[0:9])
                tris.append(v[0:3] + v[6:12])
        if tris:
            points = np.array(tris, dtype=float).reshape(-1, 3, 3)
            homogeneous = np.concatenate([points, np.ones((*points.shape[:2], 1))], axis=2)
            out.append((homogeneous @ matrix.T)[..., :3])


def ldraw_to_mm(points: np.ndarray) -> np.ndarray:
    """LDU, repère LDraw → mm, notre repère (Z vers le haut)."""
    import numpy as np

    converted = np.empty_like(points)
    converted[..., 0] = points[..., 0]
    converted[..., 1] = points[..., 2]
    converted[..., 2] = -points[..., 1]
    result: np.ndarray = converted * LDU_MM
    return result


def part_mesh(library: LDrawLibrary, ldraw_id: str) -> trimesh.Trimesh:
    """Maillage d'aperçu d'une pièce LDraw, en mm, dessous posé en Z = 0."""
    import numpy as np
    import trimesh

    tris = ldraw_to_mm(library.triangles(_dat_name(ldraw_id)))
    mesh = trimesh.Trimesh(
        vertices=tris.reshape(-1, 3), faces=np.arange(len(tris) * 3).reshape(-1, 3)
    )
    mesh.merge_vertices()
    mesh.apply_translation([0.0, 0.0, -mesh.bounds[0][2]])
    return mesh


def _dat_name(ldraw_id: str) -> str:
    return ldraw_id if ldraw_id.lower().endswith(".dat") else f"{ldraw_id}.dat"


def part_extents(library: LDrawLibrary, ldraw_id: str) -> tuple[float, float, float]:
    """Encombrement (X, Y, Z) en mm d'une pièce LDraw, dans notre repère."""
    tris = ldraw_to_mm(library.triangles(_dat_name(ldraw_id)))
    if tris.size == 0:
        raise ValueError(f"pièce LDraw sans géométrie : {ldraw_id}")
    flat = tris.reshape(-1, 3)
    size = flat.max(axis=0) - flat.min(axis=0)
    return (round(float(size[0]), 3), round(float(size[1]), 3), round(float(size[2]), 3))


@dataclass
class Comparison:
    """Comparaison d'encombrement entre notre pièce et la pièce LDraw."""

    part_id: str
    ldraw_id: str
    ours_mm: tuple[float, float, float]
    ldraw_mm: tuple[float, float, float]
    deltas_mm: tuple[float, float, float]
    ok: bool
    note: str = ""


def compare_extents(
    part_id: str,
    ldraw_id: str,
    ours: tuple[float, float, float],
    theirs: tuple[float, float, float],
    tolerance: float = COMPARE_TOLERANCE,
    *,
    any_orientation: bool = False,
) -> Comparison:
    """Compare les encombrements en ignorant l'orientation dans le plan.

    Notre encombrement XY reçoit le jeu de 2 × 0,1 mm (absent de LDraw) ;
    les deux dimensions horizontales sont triées avant comparaison. Avec
    ``any_orientation`` (axes, pins : imprimés couchés ou debout), les trois
    dimensions sont triées et aucun jeu n'est ajouté.
    """
    if any_orientation:
        a, b = sorted(ours), sorted(theirs)
        deltas = (round(a[0] - b[0], 3), round(a[1] - b[1], 3), round(a[2] - b[2], 3))
        ok = all(abs(d) <= tolerance for d in deltas)
        return Comparison(part_id, ldraw_id, ours, theirs, deltas, ok)
    gap = 2 * NOMINAL.gap_per_side
    ours_xy = sorted((ours[0] + gap, ours[1] + gap))
    theirs_xy = sorted(theirs[:2])
    deltas = (
        round(ours_xy[0] - theirs_xy[0], 3),
        round(ours_xy[1] - theirs_xy[1], 3),
        round(ours[2] - theirs[2], 3),
    )
    ok = all(abs(d) <= tolerance for d in deltas)
    return Comparison(part_id, ldraw_id, ours, theirs, deltas, ok)


def available_ids(library: LDrawLibrary, ids: Iterable[str]) -> list[str]:
    """Numéros présents dans la bibliothèque."""
    found = []
    for ldraw_id in ids:
        try:
            library.find(_dat_name(ldraw_id))
        except LDrawFileNotFoundError:
            continue
        found.append(ldraw_id)
    return found


@lru_cache(maxsize=2)
def open_library(root: Path) -> LDrawLibrary:
    """Bibliothèque partagée : son index (des milliers de fichiers) n'est lu qu'une fois."""
    return LDrawLibrary(root)
