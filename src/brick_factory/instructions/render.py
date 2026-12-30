"""Images de la notice, dessinées par nous : vue parallèle, arêtes nettes, tampon de profondeur.

Aucun programme externe ni carte graphique : le même résultat partout, y compris quand
Claude lance la notice en arrière-plan. En vue parallèle, une pièce a la même image où
qu'elle soit posée : on la dessine une fois (:class:`Sprite`) puis on la recopie avec sa
profondeur. Ajouter une étape ne coûte que ses pièces nouvelles.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from brick_factory.instructions.meshes import INHERIT, MeshReader, PartMesh
from brick_factory.parts.colors import Color

if TYPE_CHECKING:
    import numpy as np

#: Suréchantillonnage : chaque pixel final est la moyenne de SS × SS points.
SS = 2
#: Avance des arêtes vers l'œil, en LDU, pour qu'elles restent devant leur face.
_EDGE_BIAS = 0.6
_LIGHT = (-0.45, 0.62, 0.64)
"""Direction de la lumière dans le repère de l'image (droite, haut, vers l'œil)."""
_MAX_FRAGMENTS = 4_000_000
#: Points d'images de pièces gardés en mémoire (sept octets chacun).
_MAX_KEPT = 80_000_000


@dataclass(frozen=True)
class View:
    """Direction du regard, en degrés. ``elevation`` négative : vu de dessous."""

    azimuth: float = 38.0
    elevation: float = 30.0

    def axes(self) -> np.ndarray:
        """Lignes : droite, haut, profondeur (s'éloigne de l'œil), dans le repère du modèle."""
        import numpy as np

        a, e = math.radians(self.azimuth), math.radians(self.elevation)
        forward = (math.sin(a) * math.cos(e), math.cos(a) * math.cos(e), -math.sin(e))
        right = (math.cos(a), -math.sin(a), 0.0)
        up = np.cross(right, forward)
        return np.array([right, up, forward])


@dataclass(frozen=True, eq=False)
class Item:
    """Pièce à dessiner : numéro LDraw, couleur, position (4 × 4, repère redressé)."""

    key: int
    ldraw_id: str
    color: int
    matrix: np.ndarray


@dataclass(frozen=True, eq=False)
class Sprite:
    """Image d'une pièce, origine de la pièce en (0, 0)."""

    left: int
    top: int
    depth: np.ndarray
    """Profondeur en LDU, infinie hors de la pièce."""
    rgb: np.ndarray
    alpha: float
    pixels: int


@dataclass
class Picture:
    """Image finie : couleurs, opacité et coin haut gauche dans le plan de l'image (pixels)."""

    rgb: np.ndarray
    alpha: np.ndarray
    left: float
    top: float

    @property
    def size(self) -> tuple[int, int]:
        height, width = self.alpha.shape
        return width, height


class Renderer:
    """Dessine les pièces d'un modèle. ``scale`` : points d'image (avant réduction) par LDU."""

    def __init__(self, meshes: MeshReader, palette: dict[int, Color]) -> None:
        self.meshes = meshes
        self.palette = palette
        self._sprites: dict[object, Sprite | None] = {}
        self._pixels = 0

    def color(self, code: int) -> Color:
        found = self.palette.get(code)
        if found is not None:
            return found
        if code >= 0x2000000:  # couleur directe 0x2RRGGBB
            return Color(code, "", "", f"#{code & 0xFFFFFF:06X}")
        return self.palette.get(71) or Color(71, "", "", "#969696")

    def sprite(self, item: Item, view: View, scale: float, line: float) -> Sprite | None:
        import numpy as np

        turn = item.matrix[:3, :3]
        key = (item.ldraw_id, item.color, view, scale, line, np.round(turn, 4).tobytes())
        if key not in self._sprites:
            mesh = self.meshes.part(item.ldraw_id)
            sprite = None if mesh is None else self._draw(mesh, item, view, scale, line)
            self._pixels += 0 if sprite is None else sprite.depth.size
            if self._pixels > _MAX_KEPT:
                self.forget()
            self._sprites[key] = sprite
        return self._sprites[key]

    def forget(self) -> None:
        """Libère les images gardées."""
        self._sprites.clear()
        self._pixels = 0

    def _draw(self, mesh: PartMesh, item: Item, view: View, scale: float, line: float) -> Sprite:
        import numpy as np

        turn = view.axes() @ item.matrix[:3, :3]
        to_screen = np.array([[scale], [-scale], [1.0]]) * turn
        points = mesh.triangles @ to_screen.T
        margin = math.ceil(line) + 1
        low = np.floor(points[..., :2].min(axis=(0, 1))).astype(int) - margin
        high = np.ceil(points[..., :2].max(axis=(0, 1))).astype(int) + margin
        width, height = (high - low).tolist()
        points = points - np.array([low[0], low[1], 0.0])
        depth = np.full(width * height, np.inf, dtype=np.float32)
        rgb = np.zeros((width * height, 3), dtype=np.uint8)
        normals = mesh.normals @ np.linalg.inv(turn)  # n · M⁻¹ = M⁻ᵀ n
        shades = self._shade(mesh.colors, item.color)
        for part in _batches(points):
            _fill(points[part], normals[part], shades[part], width, height, depth, rgb)
        self._lines(mesh, item, to_screen, low, line, width, height, depth, rgb)
        color = self.color(item.color)
        depth = depth.reshape(height, width)
        return Sprite(
            left=int(low[0]),
            top=int(low[1]),
            depth=depth,
            rgb=rgb.reshape(height, width, 3),
            alpha=1.0 if color.alpha == 255 else max(0.35, min(color.alpha / 255, 0.7)),
            pixels=int(np.isfinite(depth).sum()),
        )

    def _shade(self, codes: np.ndarray, own: int) -> np.ndarray:
        import numpy as np

        distinct, index = np.unique(codes, return_inverse=True)
        table = [rgb_of(self.color(own if c == INHERIT else int(c)).value) for c in distinct]
        result: np.ndarray = np.array(table, dtype=np.float32)[index.reshape(-1)]
        return result

    def _lines(
        self,
        mesh: PartMesh,
        item: Item,
        to_screen: np.ndarray,
        low: np.ndarray,
        line: float,
        width: int,
        height: int,
        depth: np.ndarray,
        rgb: np.ndarray,
    ) -> None:
        """Arêtes vives, et contours des surfaces courbes visibles sous cet angle."""
        import numpy as np

        shift = np.array([low[0], low[1], 0.0])
        segments = mesh.edges @ to_screen.T - shift
        if len(mesh.outlines):
            quad = mesh.outlines @ to_screen.T - shift
            along = quad[:, 1, :2] - quad[:, 0, :2]
            sides = [
                along[:, 0] * (quad[:, k, 1] - quad[:, 0, 1])
                - along[:, 1] * (quad[:, k, 0] - quad[:, 0, 0])
                for k in (2, 3)
            ]
            segments = np.concatenate([segments, quad[sides[0] * sides[1] > 1e-6][:, :2]])
        if len(segments) == 0:
            return
        length = np.abs(segments[:, 1, :2] - segments[:, 0, :2]).max(axis=1)
        steps = np.ceil(length * 1.3).astype(int) + 1
        owner = np.repeat(np.arange(len(segments)), steps)
        rank = np.arange(steps.sum()) - np.repeat(np.r_[0, np.cumsum(steps)[:-1]], steps)
        t = (rank / np.maximum(steps[owner] - 1, 1))[:, None]
        dots = segments[owner, 0] * (1 - t) + segments[owner, 1] * t
        brush = _brush(line)
        x = np.floor(dots[:, None, 0] + brush[:, 0]).astype(int).ravel()
        y = np.floor(dots[:, None, 1] + brush[:, 1]).astype(int).ravel()
        z = np.repeat(dots[:, 2] - _EDGE_BIAS, len(brush)).astype(np.float32)
        inside = (x >= 0) & (x < width) & (y >= 0) & (y < height)
        pixel, z = y[inside] * width + x[inside], z[inside]
        # La profondeur des faces varie sous le trait : tolérance selon son épaisseur.
        visible = z <= depth[pixel] + 0.4
        pixel, z = pixel[visible], z[visible]
        np.minimum.at(depth, pixel, z)
        rgb[pixel] = self._edge_color(item.color)

    def _edge_color(self, code: int) -> tuple[int, int, int]:
        color = self.color(code)
        base = rgb_of(color.value)
        light, edge = _luminance(base), _luminance(rgb_of(color.edge))
        # Noir, marron, bleu foncé : des arêtes noires seraient invisibles.
        if light < 48 or (light < 70 and edge > light + 40):
            return tuple(int(c * 0.6 + 78) for c in base)  # type: ignore[return-value]
        return tuple(int(c * 0.22) for c in base)  # type: ignore[return-value]


def rgb_of(value: str) -> tuple[int, int, int]:
    return int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16)


def _luminance(rgb: tuple[int, int, int]) -> float:
    return 0.3 * rgb[0] + 0.59 * rgb[1] + 0.11 * rgb[2]


def _brush(line: float) -> np.ndarray:
    import numpy as np

    size = max(1, round(line))
    offsets = np.arange(size) - (size - 1) / 2
    grid = np.array([(x, y) for x in offsets for y in offsets])
    result: np.ndarray = grid[np.hypot(grid[:, 0], grid[:, 1]) <= line / 2 + 0.3]
    return result


def _batches(points: np.ndarray) -> Iterable[slice]:
    """Groupes de triangles dont la surface totale tient en mémoire."""
    import numpy as np

    size = points[..., :2].max(axis=1) - points[..., :2].min(axis=1) + 2
    area = np.cumsum(size[:, 0] * size[:, 1])
    start = 0
    while start < len(points):
        base = area[start - 1] if start else 0.0
        stop = max(start + 1, int(np.searchsorted(area, base + _MAX_FRAGMENTS)))
        yield slice(start, stop)
        start = stop


def _fill(
    points: np.ndarray,
    normals: np.ndarray,
    colors: np.ndarray,
    width: int,
    height: int,
    depth: np.ndarray,
    rgb: np.ndarray,
) -> None:
    """Remplit des triangles, ligne par ligne, en gardant le plus proche de l'œil."""
    import numpy as np

    a, b, c = points[:, 0], points[:, 1], points[:, 2]
    area = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    keep = np.abs(area) > 1e-6
    points, normals, colors, area = points[keep], normals[keep], colors[keep], area[keep]
    if len(points) == 0:
        return
    y = points[..., 1]
    first = np.maximum(np.ceil(y.min(axis=1) - 0.5).astype(int), 0)
    last = np.minimum(np.floor(y.max(axis=1) - 0.5).astype(int), height - 1)
    rows = np.maximum(last - first + 1, 0)
    owner = np.repeat(np.arange(len(points)), rows)
    if len(owner) == 0:
        return
    row = np.arange(rows.sum()) - np.repeat(np.r_[0, np.cumsum(rows)[:-1]], rows) + first[owner]
    center = row + 0.5
    left, right = np.full(len(owner), np.inf), np.full(len(owner), -np.inf)
    for i, j in ((0, 1), (1, 2), (2, 0)):
        p, q = points[:, i], points[:, j]
        low, high = np.minimum(p[:, 1], q[:, 1]), np.maximum(p[:, 1], q[:, 1])
        crosses = (low[owner] <= center) & (high[owner] >= center)
        rise = q[:, 1] - p[:, 1]
        flat = np.abs(rise) < 1e-12
        run, rise = (q[:, 0] - p[:, 0])[owner], np.where(flat, 1.0, rise)[owner]
        x = p[:, 0][owner] + (center - p[:, 1][owner]) * run / rise
        crosses &= ~flat[owner]
        left = np.where(crosses, np.minimum(left, x), left)
        right = np.where(crosses, np.maximum(right, x), right)
    filled = np.isfinite(left) & np.isfinite(right)
    owner, row, left, right = owner[filled], row[filled], left[filled], right[filled]
    start = np.maximum(np.ceil(left - 0.5 - 1e-6).astype(int), 0)
    stop = np.minimum(np.floor(right - 0.5 + 1e-6).astype(int), width - 1)
    span = np.maximum(stop - start + 1, 0)
    column = np.arange(span.sum()) - np.repeat(np.r_[0, np.cumsum(span)[:-1]], span)
    column += np.repeat(start, span)
    owner, row = np.repeat(owner, span), np.repeat(row, span)
    if len(owner) == 0:
        return
    x, yy = column + 0.5, row + 0.5
    # Calculé par triangle, puis recopié par pixel : une valeur à la fois, pas les trois sommets.
    a, ab, ac = points[:, 0], points[:, 1] - points[:, 0], points[:, 2] - points[:, 0]
    total = area[owner]
    dx, dy = x - a[:, 0][owner], yy - a[:, 1][owner]
    w1 = (dx * ac[:, 1][owner] - dy * ac[:, 0][owner]) / total
    w2 = (ab[:, 0][owner] * dy - ab[:, 1][owner] * dx) / total
    z = (a[:, 2][owner] + w1 * ab[:, 2][owner] + w2 * ac[:, 2][owner]).astype(np.float32)
    pixel = row * width + column
    np.minimum.at(depth, pixel, z)
    won = z <= depth[pixel]
    pixel, owner = pixel[won], owner[won]
    w1, w2 = w1[won, None], w2[won, None]
    n = normals[owner]
    n = n[:, 0] * (1 - w1 - w2) + n[:, 1] * w1 + n[:, 2] * w2
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)
    n *= np.where(n[:, 2:] > 0, -1.0, 1.0)  # face vue : tournée vers l'œil
    light = np.array([_LIGHT[0], _LIGHT[1], -_LIGHT[2]])
    diffuse = np.clip(n @ (light / np.linalg.norm(light)), 0, 1)
    rgb[pixel] = lit(colors[owner], diffuse)


def draw_surface(triangles: np.ndarray, colors: np.ndarray, view: View, size: int) -> np.ndarray:
    """Image carrée (``size`` pixels, fond blanc) d'une surface, une couleur par triangle."""
    import numpy as np

    side = size * SS
    points = triangles @ view.axes().T
    low, high = points.min(axis=(0, 1)), points.max(axis=(0, 1))
    scale = 0.92 * side / max(float((high - low)[:2].max()), 1e-9)
    points = (points - (low + high) / 2) * np.array([scale, -scale, scale])
    points += np.array([side / 2, side / 2, 0.0])
    normals = np.cross(points[:, 1] - points[:, 0], points[:, 2] - points[:, 0])
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
    corners = np.repeat(normals[:, None], 3, axis=1)
    depth = np.full(side * side, np.inf, dtype=np.float32)
    rgb = np.full((side * side, 3), 255, dtype=np.uint8)
    for part in _batches(points):
        _fill(points[part], corners[part], colors[part], side, side, depth, rgb)
    small = _shrink(rgb.reshape(side, side, 3).astype(np.float32))
    result: np.ndarray = small.astype(np.uint8)
    return result


def lit(colors: np.ndarray, diffuse: np.ndarray) -> np.ndarray:
    """Éclairage doux : ombres jamais noires, dessus un peu plus clair que la teinte."""
    import numpy as np

    level = (0.70 + 0.38 * diffuse)[:, None]
    bright = np.clip(level - 0.96, 0, None) * 1.4
    shaded = colors * np.minimum(level, 1.04)
    result: np.ndarray = np.clip(shaded + (255 - shaded) * bright, 0, 255).astype(np.uint8)
    return result


@dataclass
class Canvas:
    """Vue d'un modèle en cours de montage. On ajoute des pièces, on en tire des images."""

    renderer: Renderer
    view: View
    scale: float
    line: float
    left: int
    top: int
    depth: np.ndarray
    rgb: np.ndarray
    owner: np.ndarray
    """Clé de la pièce visible en chaque point (−1 : fond)."""
    glass: list[Item] = field(default_factory=list)
    """Pièces transparentes, mélangées au moment de l'image."""

    @classmethod
    def around(
        cls,
        renderer: Renderer,
        view: View,
        scale: float,
        items: Sequence[Item],
        line: float = 2.0,
        margin: int = 24,
    ) -> Canvas:
        """Toile assez grande pour toutes ces pièces."""
        import numpy as np

        low, high = screen_box(renderer.meshes, items, view)
        left, top = (np.floor(low * scale).astype(int) - margin).tolist()
        right, bottom = (np.ceil(high * scale).astype(int) + margin).tolist()
        shape = (bottom - top, right - left)
        return cls(
            renderer,
            view,
            scale,
            line,
            left,
            top,
            np.full(shape, np.inf, dtype=np.float32),
            np.zeros((*shape, 3), dtype=np.uint8),
            np.full(shape, -1, dtype=np.int32),
        )

    def copy(self) -> Canvas:
        return Canvas(
            self.renderer, self.view, self.scale, self.line, self.left, self.top,
            self.depth.copy(), self.rgb.copy(), self.owner.copy(), list(self.glass),
        )  # fmt: skip

    def add(self, items: Iterable[Item]) -> None:
        for item in items:
            if self.renderer.color(item.color).alpha < 255:
                self.glass.append(item)
            else:
                self._stamp(item)

    def _place(self, item: Item) -> tuple[Sprite, tuple[slice, slice], tuple[slice, slice], float]:
        """Image de la pièce, zone de la toile, zone de l'image, profondeur."""
        import numpy as np

        sprite = self.renderer.sprite(item, self.view, self.scale, self.line)
        height, width = self.depth.shape
        empty = (slice(0, 0), slice(0, 0))
        if sprite is None:
            nothing = np.zeros((0, 0), dtype=np.float32)
            return Sprite(0, 0, nothing, np.zeros((0, 0, 3)), 1.0, 0), empty, empty, 0.0
        x, y, z = (self.view.axes() @ item.matrix[:3, 3]).tolist()
        left = round(x * self.scale) + sprite.left - self.left
        top = round(-y * self.scale) + sprite.top - self.top
        h, w = sprite.depth.shape
        x0, x1 = max(left, 0), min(left + w, width)
        y0, y1 = max(top, 0), min(top + h, height)
        if x0 >= x1 or y0 >= y1:
            return sprite, empty, empty, z
        target = (slice(y0, y1), slice(x0, x1))
        source = (slice(y0 - top, y1 - top), slice(x0 - left, x1 - left))
        return sprite, target, source, z

    def _stamp(self, item: Item) -> None:
        import numpy as np

        sprite, target, source, z = self._place(item)
        depth = sprite.depth[source] + z
        front = depth < self.depth[target]
        np.copyto(self.depth[target], depth, where=front)
        np.copyto(self.rgb[target], sprite.rgb[source], where=front[..., None])
        np.copyto(self.owner[target], item.key, where=front)

    def _finish(self) -> Canvas:
        """Toile avec les pièces transparentes, de la plus lointaine à la plus proche."""
        import numpy as np

        if not self.glass:
            return self
        done = self.copy()
        far = self.view.axes()[2]
        for item in sorted(self.glass, key=lambda i: -float(far @ i.matrix[:3, 3])):
            sprite, target, source, z = done._place(item)
            depth = sprite.depth[source] + z
            front = depth < done.depth[target]
            below = np.where(
                np.isfinite(done.depth[target])[..., None], done.rgb[target], np.uint8(238)
            )
            mix = sprite.rgb[source] * sprite.alpha + below * (1 - sprite.alpha)
            done.rgb[target][front] = mix[front].astype(np.uint8)
            done.depth[target][front] = depth[front]
            done.owner[target][front] = item.key
        return done

    def visible(self, items: Iterable[Item]) -> dict[int, float]:
        """Part visible de chaque pièce (1 = rien ne la cache)."""
        import numpy as np

        owner = self._finish().owner
        result = {}
        for item in items:
            sprite, target, _, _ = self._place(item)
            seen = int(np.count_nonzero(owner[target] == item.key))
            result[item.key] = seen / sprite.pixels if sprite.pixels else 1.0
        return result

    def picture(
        self,
        highlight: Iterable[int] = (),
        outline: tuple[int, int, int] = (255, 90, 0),
        outline_width: float = 0.0,
    ) -> Picture:
        """Image recadrée. Les pièces ``highlight`` sont cernées de la couleur ``outline``."""
        import numpy as np
        from scipy import ndimage

        done = self._finish()
        solid = done.owner >= 0
        if not solid.any():
            return Picture(np.zeros((1, 1, 3), np.uint8), np.zeros((1, 1), np.uint8), 0, 0)
        pad = math.ceil(outline_width) + SS
        rows, cols = np.flatnonzero(solid.any(axis=1)), np.flatnonzero(solid.any(axis=0))
        # Bords pairs : la réduction garde le même calage d'une étape à l'autre.
        y0, x0 = (max(0, (int(v[0]) - pad) // SS * SS) for v in (rows, cols))
        y1 = min(done.depth.shape[0], int(rows[-1]) + pad + 1)
        x1 = min(done.depth.shape[1], int(cols[-1]) + pad + 1)
        y1, x1 = y0 + (y1 - y0) // SS * SS, x0 + (x1 - x0) // SS * SS
        window = (slice(y0, y1), slice(x0, x1))
        rgb, alpha = done.rgb[window].astype(np.float32), solid[window].astype(np.float32)
        rgb *= _contact_shade(done.depth[window])[..., None]
        keys = list(highlight)
        if keys and outline_width > 0:
            fresh = np.isin(done.owner[window], keys)
            if fresh.any():
                around = _around(fresh, math.ceil(outline_width) + 1)
                distance = ndimage.distance_transform_edt(~fresh[around])
                ring = (distance > 0) & (distance <= outline_width)
                rgb[around][ring] = outline
                alpha[around][ring] = 1.0
        total = _shrink(alpha)
        color = _shrink(rgb * alpha[..., None]) / np.maximum(total, 1e-6)[..., None]
        return Picture(
            np.clip(color, 0, 255).astype(np.uint8),
            np.clip(total * 255, 0, 255).astype(np.uint8),
            (self.left + x0) / SS,
            (self.top + y0) / SS,
        )


def _around(mask: np.ndarray, margin: int) -> tuple[slice, slice]:
    """Rectangle qui contient les points vrais, agrandi de ``margin``."""
    import numpy as np

    rows, cols = np.flatnonzero(mask.any(axis=1)), np.flatnonzero(mask.any(axis=0))
    return (
        slice(max(int(rows[0]) - margin, 0), int(rows[-1]) + margin + 1),
        slice(max(int(cols[0]) - margin, 0), int(cols[-1]) + margin + 1),
    )


def _contact_shade(depth: np.ndarray) -> np.ndarray:
    """Assombrit un peu les creux : ce qui est derrière ses voisins proches."""
    import numpy as np
    from scipy import ndimage

    small = depth[::4, ::4]
    known = np.isfinite(small)
    if not known.any():
        return np.ones_like(depth)
    filled = np.where(known, small, 0.0)
    weight = ndimage.gaussian_filter(known.astype(np.float32), 5)
    around = ndimage.gaussian_filter(filled, 5) / np.maximum(weight, 1e-3)
    around = np.repeat(np.repeat(around, 4, axis=0), 4, axis=1)[: depth.shape[0], : depth.shape[1]]
    behind = np.clip(np.where(np.isfinite(depth), depth, 0.0) - around - 3, 0, 30) / 30
    result: np.ndarray = (1 - 0.22 * behind).astype(np.float32)
    return result


def _shrink(image: np.ndarray) -> np.ndarray:
    h, w = image.shape[0] // SS * SS, image.shape[1] // SS * SS
    total = image[0:h:SS, 0:w:SS].copy()
    for y in range(SS):
        for x in range(SS):
            if x or y:
                total += image[y:h:SS, x:w:SS]
    total /= SS * SS
    return total


def item_boxes(
    meshes: MeshReader, items: Sequence[Item], view: View
) -> tuple[np.ndarray, np.ndarray]:
    """Encombrement (droite, bas) de chaque pièce dans le plan de l'image, en LDU (n × 2)."""
    import numpy as np

    axes = view.axes()[:2] * np.array([[1.0], [-1.0]])
    known: dict[object, tuple[np.ndarray, np.ndarray]] = {}
    lows, highs = np.zeros((len(items), 2)), np.zeros((len(items), 2))
    for n, item in enumerate(items):
        turn = item.matrix[:3, :3]
        key = (item.ldraw_id, np.round(turn, 4).tobytes())
        if key not in known:
            mesh = meshes.part(item.ldraw_id)
            flat = np.zeros((1, 2)) if mesh is None else mesh.points @ (axes @ turn).T
            known[key] = flat.min(axis=0), flat.max(axis=0)
        shift = axes @ item.matrix[:3, 3]
        lows[n], highs[n] = known[key][0] + shift, known[key][1] + shift
    return lows, highs


def screen_box(
    meshes: MeshReader, items: Sequence[Item], view: View
) -> tuple[np.ndarray, np.ndarray]:
    """Encombrement (droite, bas) de l'ensemble dans le plan de l'image, en LDU."""
    import numpy as np

    if not items:
        return np.zeros(2), np.zeros(2)
    lows, highs = item_boxes(meshes, items, view)
    return lows.min(axis=0), highs.max(axis=0)
