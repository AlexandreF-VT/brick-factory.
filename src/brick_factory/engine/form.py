"""De la forme 3D à la grille de briques : lecture, mise à l'échelle, voxels, couleurs.

Une cellule fait un tenon de côté et une plaque de haut (8 × 8 × 3,2 mm). Chaque
cellule est elle-même mesurée sur 4 × 4 × 2 points : c'est ce qui permet ensuite de
choisir une pente plutôt qu'un escalier.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.parts.colors import Color
from brick_factory.parts.nominal import NOMINAL

if TYPE_CHECKING:
    import numpy as np
    import trimesh

#: Points de mesure par cellule : largeur, profondeur, hauteur.
FINE = (4, 4, 2)
CELL_MM = (NOMINAL.pitch, NOMINAL.pitch, NOMINAL.plate_height)
MIN_SIZE, MAX_SIZE = 4, 100
FORMATS = (".stl", ".obj", ".ply", ".glb", ".gltf", ".off", ".3mf")
#: Formats où l'axe Y pointe vers le haut ; les autres suivent l'usage de l'impression 3D.
_Y_UP = (".glb", ".gltf")
#: Couleur d'une cellule cachée : n'importe laquelle convient.
ANY = -1
#: Déformation admise d'un axe pour tomber juste sur la grille.
_MAX_STRETCH = 0.06
_MAX_TRIANGLES = 3_000_000


@dataclass
class Form:
    """Forme à construire, sur la grille. Tableaux indexés [x, y, z]."""

    full: np.ndarray
    """Cellules à remplir."""
    tint: np.ndarray
    """Rang dans ``colors``, ou ``ANY`` à l'intérieur."""
    fine: np.ndarray
    """Forme d'origine, à la finesse ``FINE``."""
    colors: list[Color]
    warnings: list[str] = field(default_factory=list)
    clear: np.ndarray | None = None
    """Cellules où aucune pièce ne doit aller (passage d'un axe, débattement d'une roue)."""


def natural_up(path: Path) -> Literal["y", "z"]:
    """Axe vertical habituel de ce format de fichier."""
    return "y" if path.suffix.lower() in _Y_UP else "z"


def load_mesh(path: Path, up: Literal["auto", "y", "z"] = "auto") -> list[trimesh.Trimesh]:
    """Objets d'un fichier 3D, Z vers le haut."""
    import numpy as np
    import trimesh

    path = path.expanduser()
    if not path.is_file():
        raise NotFoundError(f"fichier introuvable : {path}")
    suffix = path.suffix.lower()
    if suffix not in FORMATS:
        raise BrickFactoryError(
            f"format {suffix or 'inconnu'} non lu : donner {', '.join(FORMATS)}"
        )
    try:
        scene = trimesh.load_scene(path)
        meshes = [m for m in scene.dump() if isinstance(m, trimesh.Trimesh) and len(m.faces)]
    except Exception as error:  # chaque lecteur a ses propres exceptions
        raise BrickFactoryError(f"fichier 3D illisible : {path.name} ({error})") from error
    if not meshes:
        raise BrickFactoryError(f"aucune surface dans {path.name}")
    if sum(len(m.faces) for m in meshes) > _MAX_TRIANGLES:
        raise BrickFactoryError(f"{path.name} dépasse {_MAX_TRIANGLES} triangles : le simplifier")
    if (natural_up(path) if up == "auto" else up) == "y":
        turn = np.array([[1.0, 0, 0, 0], [0, 0, -1, 0], [0, 1, 0, 0], [0, 0, 0, 1]])
        for mesh in meshes:
            mesh.apply_transform(turn)
    return meshes


def build_form(
    meshes: list[trimesh.Trimesh],
    size: int,
    palette: list[Color],
    max_colors: int,
    default: Color | None = None,
    seal: bool = False,
) -> Form:
    """Met la forme à l'échelle (``size`` : plus grande dimension, en tenons) et la découpe.

    ``default`` : couleur unique, à la place de celles du fichier. ``seal`` : remplit
    l'intérieur d'une surface trouée ou en coquille (forme reconstruite depuis des photos).
    """
    import numpy as np

    if not MIN_SIZE <= size <= MAX_SIZE:
        raise BrickFactoryError(f"taille {size} : choisir entre {MIN_SIZE} et {MAX_SIZE} tenons")
    corners = np.array([m.bounds for m in meshes])
    low, high = corners[:, 0].min(axis=0), corners[:, 1].max(axis=0)
    extent = high - low
    if not np.isfinite(extent).all() or extent.max() <= 0:
        raise BrickFactoryError("forme vide ou plate")
    scale = size * NOMINAL.pitch / float(extent.max())
    cell = np.array(CELL_MM)
    # Le reste se répartit de chaque côté ; le dessous reste posé sur la grille.
    wanted = extent * scale / cell
    cells = np.maximum(np.rint(wanted), 1).astype(int)
    # Étirer un peu chaque axe pour tomber sur un nombre entier de cellules : les
    # murs droits restent droits. Trop étirer déformerait : on centre alors la forme.
    stretch = cells / np.maximum(wanted, 1e-9)
    loose = np.abs(stretch - 1) > _MAX_STRETCH
    cells[loose] = np.maximum(np.ceil(wanted[loose]), 1).astype(int)
    stretch[loose] = 1.0
    scale = scale * stretch
    margin = (cells * cell - extent * scale) / 2
    margin[2] = 0.0
    offset = margin - low * scale

    fine_shape = tuple(int(n * f) for n, f in zip(cells, FINE, strict=True))
    step = cell / np.array(FINE)
    fine = np.zeros(fine_shape, dtype=bool)
    for mesh in meshes:
        for body in _bodies(mesh):
            fine |= _fill(body * scale + offset, step, fine_shape)
    if seal:
        fine |= _inner(meshes, scale, offset, step, fine_shape)
    blocks = fine.reshape(cells[0], FINE[0], cells[1], FINE[1], cells[2], FINE[2])
    full = blocks.mean(axis=(1, 3, 5)) >= 0.5
    form = Form(full, np.full(full.shape, ANY, dtype=np.int16), fine, [])
    if not full.any():
        raise BrickFactoryError("forme trop fine à cette taille : augmenter la taille")
    kept = float(full.sum() * np.prod(FINE)) / float(fine.sum())
    if kept < 0.7:
        form.warnings.append(
            f"des parties fines disparaissent (volume gardé : {kept:.0%}) : augmenter la taille"
        )
    _paint(form, meshes, scale, offset, palette, max_colors, default)
    return form


def _inner(
    meshes: list[trimesh.Trimesh],
    scale: np.ndarray,
    offset: np.ndarray,
    step: np.ndarray,
    shape: tuple[int, ...],
) -> np.ndarray:
    """Cellules enfermées par la surface, sol compris : ce que l'air n'atteint pas."""
    import numpy as np
    from scipy.ndimage import binary_closing, binary_fill_holes

    wall = np.zeros(tuple(n + 4 for n in shape), dtype=bool)
    for number, mesh in enumerate(meshes):
        # Assez de points pour que la paroi n'ait pas de trou à cette finesse.
        spread = float(mesh.area) * float(np.prod(scale)) ** (2 / 3) / float(step.min()) ** 2
        points = _surface(mesh, int(np.clip(8 * spread, 2_000, 6_000_000)), seed=number)[0]
        index = np.floor((points * scale + offset) / step).astype(int) + 2
        index = np.clip(index, 1, np.array(wall.shape) - 2)
        wall[tuple(index.T)] = True
    wall = binary_closing(wall, structure=np.ones((3, 3, 3), dtype=bool))
    wall[:, :, 0] = True  # le sol ferme une forme sans dessous
    wall[:, :, 1] = True
    inside: np.ndarray = binary_fill_holes(wall) & ~wall
    return inside[2:-2, 2:-2, 2:-2]


def components(mesh: trimesh.Trimesh) -> np.ndarray:
    """Numéro du volume séparé auquel appartient chaque face."""
    import numpy as np
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    _, vertex = np.unique(mesh.vertices.round(6), axis=0, return_inverse=True)
    faces = vertex.reshape(-1)[mesh.faces]
    links = np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]]])
    size = int(faces.max()) + 1
    graph = coo_matrix((np.ones(len(links)), (links[:, 0], links[:, 1])), shape=(size, size))
    label = connected_components(graph, directed=False)[1]
    owner: np.ndarray = np.unique(label[faces[:, 0]], return_inverse=True)[1].reshape(-1)
    return owner


def _bodies(mesh: trimesh.Trimesh) -> list[np.ndarray]:
    """Triangles de chaque volume séparé : deux volumes qui se croisent s'additionnent."""
    import numpy as np

    triangles = np.asarray(mesh.triangles, dtype=float)
    owner = components(mesh)
    if not owner.any():
        return [triangles]
    order = np.argsort(owner, kind="stable")
    cuts = np.flatnonzero(np.diff(owner[order])) + 1
    groups = [triangles[g] for g in np.split(order, cuts)]
    solid = [g for g in groups if len(g) >= 4]
    if len(solid) <= 200:
        return solid
    # Poussière de reconstruction : les gros volumes à part, le reste ensemble.
    solid.sort(key=len, reverse=True)
    return [*solid[:200], np.concatenate(solid[200:])]


def _fill(triangles: np.ndarray, step: np.ndarray, shape: tuple[int, ...]) -> np.ndarray:
    """Remplit un volume, en ne calculant que son encombrement."""
    import numpy as np

    from brick_factory.geometry.voxels import solid_grid

    points = triangles.reshape(-1, 3)
    low = np.clip(np.floor(points.min(axis=0) / step).astype(int), 0, shape)
    high = np.clip(np.ceil(points.max(axis=0) / step).astype(int), 0, shape)
    result = np.zeros(shape, dtype=bool)
    if (high > low).all():
        x, y, z = (slice(int(a), int(b)) for a, b in zip(low, high, strict=True))
        size = high - low
        result[x, y, z] = solid_grid(
            triangles, tuple(low * step), tuple(step), (int(size[0]), int(size[1]), int(size[2]))
        )
    return result


def visible(full: np.ndarray) -> np.ndarray:
    """Cellules qui ont au moins une face à l'air libre."""
    import numpy as np

    padded = np.pad(full, 1)
    hidden = np.ones(full.shape, dtype=bool)
    for axis in range(3):
        for shift in (-1, 1):
            hidden &= np.roll(padded, shift, axis)[1:-1, 1:-1, 1:-1]
    result: np.ndarray = full & ~hidden
    return result


# --- Couleurs --------------------------------------------------------------------


def _paint(
    form: Form,
    meshes: list[Any],
    scale: np.ndarray,
    offset: np.ndarray,
    palette: list[Color],
    max_colors: int,
    default: Color | None,
) -> None:
    import numpy as np
    from scipy.ndimage import distance_transform_edt, uniform_filter

    shown = visible(form.full)
    if default is not None:
        form.colors = [default]
        form.tint[shown] = 0
        return
    target = lab(np.array([_rgb(c.value) for c in palette], dtype=float))
    counts = np.zeros((*form.full.shape, len(palette)), dtype=np.float32)
    area = sum(float(m.area) for m in meshes) or 1.0
    wanted = min(600_000, max(20_000, int(shown.sum()) * 40))
    for number, mesh in enumerate(meshes):
        amount = max(200, int(wanted * float(mesh.area) / area))
        points, normals, rgb = _surface(mesh, amount, seed=number)
        points = points * scale + offset
        # Une face noyée dans un autre volume ne se voit pas : sa couleur ne compte pas.
        outer = ~(
            _inside(form.fine, points - 2 * normals) & _inside(form.fine, points + 2 * normals)
        )
        points, normals, rgb = points[outer], normals[outer], rgb[outer]
        nearest = _nearest(lab(rgb), target)
        # Un point de la surface appartient à la cellule qui est juste derrière lui.
        done = np.zeros(len(points), dtype=bool)
        for depth in (-1.5, 1.5, -4.0, 4.0):
            index = np.floor((points + normals * depth) / np.array(CELL_MM)).astype(int)
            inside = ((index >= 0) & (index < shown.shape)).all(axis=1) & ~done
            inside[inside] = shown[tuple(index[inside].T)]
            np.add.at(counts, (*index[inside].T, nearest[inside]), 1.0)
            done |= inside
    if not counts.any():
        form.colors = [palette[0]]
        form.tint[shown] = 0
        return
    # Les voisines pèsent un peu : pas de cellule isolée d'une autre teinte.
    counts += uniform_filter(counts, size=(3, 3, 3, 1), mode="constant") * 27 * 0.4
    counts[~shown] = 0
    kept = _reduce(counts.reshape(-1, len(palette)), target, max_colors)
    distance = _distances(target, target[kept])
    cost = counts @ distance.astype(np.float32)
    choice = cost.argmin(axis=-1)
    seen = counts.sum(axis=-1) > 0
    where = distance_transform_edt(~seen, return_distances=False, return_indices=True)
    choice = choice[tuple(where)]
    form.tint[shown] = choice[shown]
    used = np.unique(form.tint[shown])
    rank = np.zeros(len(kept), dtype=np.int16)
    rank[used] = np.arange(len(used))
    form.tint[shown] = rank[form.tint[shown]]
    form.colors = [palette[kept[i]] for i in used]


def _inside(fine: np.ndarray, points: np.ndarray) -> np.ndarray:
    import numpy as np

    index = np.floor(points / (np.array(CELL_MM) / np.array(FINE))).astype(int)
    result: np.ndarray = ((index >= 0) & (index < fine.shape)).all(axis=1)
    result[result] = fine[tuple(index[result].T)]
    return result


def _surface(mesh: Any, count: int, seed: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Points tirés sur la surface : position, normale, couleur (0 à 255)."""
    import numpy as np

    rng = np.random.default_rng(seed)
    triangles = np.asarray(mesh.triangles, dtype=float)
    cross = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    size = np.linalg.norm(cross, axis=1)
    if size.sum() <= 0:
        return np.zeros((0, 3)), np.zeros((0, 3)), np.zeros((0, 3))
    face = rng.choice(len(size), count, p=size / size.sum())
    a, b = rng.random((2, count))
    fold = a + b > 1
    a[fold], b[fold] = 1 - a[fold], 1 - b[fold]
    weights = np.stack([1 - a - b, a, b], axis=1)
    points = np.einsum("ni,nij->nj", weights, triangles[face])
    normals = cross[face] / size[face][:, None]
    return points, normals, _colors(mesh, face, weights)


def face_colors(mesh: Any) -> np.ndarray:
    """Couleur (0 à 255) au centre de chaque face."""
    import numpy as np

    count = len(mesh.faces)
    return _colors(mesh, np.arange(count), np.full((count, 3), 1 / 3))


def _colors(mesh: Any, face: np.ndarray, weights: np.ndarray) -> np.ndarray:
    import numpy as np

    visual = mesh.visual
    grey = np.full((len(face), 3), 150.0)
    if visual.kind == "texture":
        material = visual.material
        if hasattr(material, "baseColorFactor"):  # glTF : facteur en lumière linéaire
            factor = material.baseColorFactor
            image = material.baseColorTexture
            base = np.array([1.0, 1, 1] if factor is None else factor[:3], dtype=float)
            if factor is not None and np.issubdtype(np.asarray(factor).dtype, np.integer):
                base = base / 255
            tone = np.where(base <= 0.0031308, base * 12.92, 1.055 * base ** (1 / 2.4) - 0.055)
        else:
            image = getattr(material, "image", None)
            tone = np.asarray(material.main_color[:3], dtype=float) / 255
            if image is not None:
                tone = np.ones(3)
        if image is None or visual.uv is None:
            return np.tile(tone * 255, (len(face), 1))
        uv = np.einsum("ni,nij->nj", weights, np.asarray(visual.uv)[mesh.faces[face]])
        pixels = np.asarray(image.convert("RGB"), dtype=float)
        height, width = pixels.shape[:2]
        # Hors de 0 à 1, l'image se répète ; pile sur 1, on reste sur le dernier pixel.
        near = (uv > -1e-6) & (uv < 1 + 1e-6)
        u, v = np.where(near, uv.clip(0, 1), uv % 1).T
        column = np.minimum((u * width).astype(int), width - 1)
        row = np.minimum(((1 - v) * height).astype(int), height - 1)
        result: np.ndarray = pixels[row, column] * tone
        return result
    if visual.kind == "vertex":
        shades = np.asarray(visual.vertex_colors, dtype=float)[:, :3][mesh.faces[face]]
        blended: np.ndarray = np.einsum("ni,nij->nj", weights, shades)
        return blended
    if visual.kind == "face":
        plain: np.ndarray = np.asarray(visual.face_colors, dtype=float)[face, :3]
        return plain
    return grey


def _rgb(value: str) -> tuple[int, int, int]:
    return int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16)


def lab(rgb: np.ndarray) -> np.ndarray:
    """sRGB (0 à 255) → CIE Lab : les distances y suivent l'œil."""
    import numpy as np

    c = np.asarray(rgb, dtype=float) / 255
    linear = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    matrix = np.array(
        [[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]]
    )
    xyz = linear @ matrix.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack(
        [116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])],
        axis=-1,
    )


def _distances(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    import numpy as np

    result: np.ndarray = np.linalg.norm(a[:, None, :] - b[None, :, :], axis=2)
    return result


def _nearest(colors: np.ndarray, target: np.ndarray) -> np.ndarray:
    import numpy as np

    if len(colors) == 0:
        return np.zeros(0, dtype=int)
    parts = np.array_split(colors, len(colors) // 50_000 + 1)
    return np.concatenate([_distances(part, target).argmin(axis=1) for part in parts])


def _reduce(counts: np.ndarray, target: np.ndarray, limit: int) -> list[int]:
    """Teintes gardées : on retire une à une celle qui manquera le moins."""
    import numpy as np

    total = counts.sum(axis=0)
    # Moins de 0,5 % de la surface : une nuance, pas une couleur voulue.
    kept = [int(i) for i in np.flatnonzero(total > 0.005 * total.sum())]
    distance = _distances(target, target)
    while len(kept) > max(1, limit):
        costs = []
        for candidate in kept:
            others = [k for k in kept if k != candidate]
            costs.append(float((total * distance[:, others].min(axis=1)).sum()))
        kept.pop(int(np.argmin(costs)))
    return kept
