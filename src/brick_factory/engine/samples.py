"""Formes d'exemple, dessinées ici : essayer le moteur sans fichier, et le tester.

Unités libres, Z vers le haut, l'avant vers −Y.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

from brick_factory.errors import NotFoundError

if TYPE_CHECKING:
    import trimesh

RED, BLUE, WHITE, BLACK = (180, 0, 0), (30, 90, 168), (244, 244, 244), (27, 42, 52)
GREEN, BROWN, GREY, YELLOW = (0, 133, 43), (95, 49, 9), (150, 150, 150), (250, 200, 10)
SKY = (157, 195, 247)
Rgb = tuple[int, int, int]


def _tinted(mesh: Any, color: Rgb, at: tuple[float, float, float] = (0, 0, 0)) -> Any:
    mesh.apply_translation(at)
    mesh.visual.face_colors = (*color, 255)
    return mesh


def _box(color: Rgb, low: tuple[float, float, float], high: tuple[float, float, float]) -> Any:
    import trimesh

    middle = [(a + b) / 2 for a, b in zip(low, high, strict=True)]
    size = [b - a for a, b in zip(low, high, strict=True)]
    return _tinted(trimesh.creation.box(size), color, (middle[0], middle[1], middle[2]))


def _hull(color: Rgb, points: Sequence[tuple[float, float, float]]) -> Any:
    import numpy as np
    import trimesh

    return _tinted(trimesh.convex.convex_hull(np.array(points, dtype=float)), color)


def _wheel(x: float, y: float, z: float, radius: float, width: float) -> Any:
    import numpy as np
    import trimesh

    mesh = trimesh.creation.cylinder(radius=radius, height=width, sections=40)
    turn = np.eye(4)[[2, 1, 0, 3]] * np.array([1, 1, -1, 1])  # axe Z → axe X
    mesh.apply_transform(turn)
    return _tinted(mesh, BLACK, (x, y, z))


def house() -> list[trimesh.Trimesh]:
    """Maison : murs blancs, toit rouge à deux pentes, porte, fenêtres, cheminée."""
    roof = [(x, y, z) for x in (-1, 21) for y, z in ((-1, 9.6), (17, 9.6), (8, 20.4))]
    parts = [
        _box(WHITE, (0, 0, 0), (20, 16, 9.7)),
        _hull(RED, roof),
        _box(BROWN, (8, -0.4, 0), (12, 0.6, 7)),
        _box(GREY, (15, 10, 12), (18, 13, 21)),
    ]
    for x in (2, 15):
        parts.append(_box(SKY, (x, -0.4, 3.2), (x + 3, 0.6, 6.8)))
    return parts


def car() -> list[trimesh.Trimesh]:
    """Petite voiture : caisse rouge, vitres bleues, capot incliné, quatre roues."""
    cabin: list[tuple[float, float, float]] = [(x, y, 6) for x in (0.5, 9.5) for y in (6, 17)]
    cabin += [(x, y, 10.2) for x in (1, 9) for y in (9, 15.5)]
    hood = [(x, y, z) for x in (0, 10) for y, z in ((0, 2), (0, 5), (6, 6.4), (6, 2))]
    parts = [
        _box(RED, (0, 6, 2), (10, 22, 6.4)),
        _hull(RED, hood),
        _hull(SKY, cabin),
        _box(RED, (1, 9, 10), (9, 15.5, 11)),
        _box(YELLOW, (1, -0.3, 3.4), (3, 0.7, 4.8)),
        _box(YELLOW, (7, -0.3, 3.4), (9, 0.7, 4.8)),
    ]
    parts += [_wheel(x, y, 2.2, 2.2, 2) for x in (0.6, 9.4) for y in (4.5, 17.5)]
    return parts


def tree() -> list[trimesh.Trimesh]:
    """Arbre : tronc marron, feuillage rond vert."""
    import trimesh

    trunk = trimesh.creation.cylinder(radius=1.6, height=8)
    leaves = trimesh.creation.icosphere(subdivisions=4, radius=6)
    return [_tinted(trunk, BROWN, (0, 0, 4)), _tinted(leaves, GREEN, (0, 0, 12))]


def sphere() -> list[trimesh.Trimesh]:
    """Boule posée sur la table."""
    import trimesh

    return [_tinted(trimesh.creation.icosphere(subdivisions=4, radius=10), BLUE)]


def pyramid() -> list[trimesh.Trimesh]:
    """Pyramide à base carrée."""
    base = [(x, y, 0.0) for x in (0, 20) for y in (0, 20)]
    return [_hull(YELLOW, [*base, (10.0, 10.0, 12.0)])]


def cylinder() -> list[trimesh.Trimesh]:
    """Tour ronde."""
    import trimesh

    return [_tinted(trimesh.creation.cylinder(radius=6, height=24), GREY)]


def ring() -> list[trimesh.Trimesh]:
    """Anneau couché."""
    import trimesh

    return [_tinted(trimesh.creation.torus(major_radius=9, minor_radius=3), RED)]


def bridge() -> list[trimesh.Trimesh]:
    """Pont : deux piles et un long tablier."""
    return [
        _box(GREY, (0, 0, 0), (4, 6, 9)),
        _box(GREY, (24, 0, 0), (28, 6, 9)),
        _box(RED, (-2, 0, 9), (30, 6, 11)),
    ]


def table() -> list[trimesh.Trimesh]:
    """Table : plateau en porte-à-faux sur quatre pieds."""
    legs = [(x, y) for x in (1, 17) for y in (1, 11)]
    parts = [_box(BROWN, (x, y, 0), (x + 2, y + 2, 10)) for x, y in legs]
    return [*parts, _box(WHITE, (0, 0, 10), (20, 14, 11.5))]


def mushroom() -> list[trimesh.Trimesh]:
    """Champignon : large chapeau sur un pied étroit."""
    import trimesh

    ball = trimesh.creation.icosphere(subdivisions=4, radius=8)
    cap = trimesh.convex.convex_hull(ball.vertices[ball.vertices[:, 2] >= 0])
    stem = trimesh.creation.cylinder(radius=2.5, height=8)
    return [_tinted(stem, WHITE, (0, 0, 4)), _tinted(cap, RED, (0, 0, 7.5))]


SAMPLES: dict[str, Callable[[], list[Any]]] = {
    "maison": house,
    "voiture": car,
    "arbre": tree,
    "boule": sphere,
    "pyramide": pyramid,
    "tour": cylinder,
    "anneau": ring,
    "pont": bridge,
    "table": table,
    "champignon": mushroom,
}


def sample(name: str) -> list[trimesh.Trimesh]:
    """Forme d'exemple par son nom."""
    try:
        return SAMPLES[name.strip().lower()]()
    except KeyError:
        raise NotFoundError(f"exemple inconnu : {name} (choix : {', '.join(SAMPLES)})") from None
