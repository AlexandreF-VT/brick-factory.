"""Minifig personnalisée : couleurs, coiffure, visage, torse et accessoire.

Les pièces viennent de la bibliothèque LDraw. Le visage et le motif du torse sont ajoutés en
léger relief (0,4 mm) dans des pièces embarquées avec le modèle : imprimés dans la couleur de
la pièce, ils se peignent ensuite facilement. Ces détails demandent la buse de 0,2 mm.

Repère : celui de LDraw (LDU, Y vers le bas, l'avant vers −Z).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from itertools import pairwise
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field, field_validator

from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.parts.colors import resolve_color
from brick_factory.parts.placement import Transform
from brick_factory.project.model import Brick, place
from brick_factory.project.palettes import lightness

if TYPE_CHECKING:
    import numpy as np

    from brick_factory.project.store import Store, Version
    from brick_factory.sources.ldraw_geometry import LDrawLibrary

MINIFIG_FILE = "minifig.json"

#: Coiffures et chapeaux, posés sur la tête à la même origine qu'elle.
HAIR: dict[str, str | None] = {
    "aucune": None,
    "cheveux courts": "62810",
    "cheveux coiffés": "3901",
    "cheveux en bataille": "87991",
    "cheveux mi-longs": "88283",
    "queue de cheval": "87990",
    "casquette": "11303",
    "bonnet": "41334",
    "chapeau de cow-boy": "15424",
    "haut-de-forme": "3878",
    "toque de cuisine": "3898",
    "chapeau pointu": "17349",
    "casque de chantier": "3833",
}
#: Accessoires tenus droit : pièce, point du manche pris dans la main (Y LDraw), tête en bas.
TOOLS: dict[str, tuple[str, float, bool] | None] = {
    "aucun": None,
    "balai": ("3836", 32.0, False),
    "pelle": ("3837", 12.0, True),
    "mégaphone": ("4349", 15.0, False),
    "loupe": ("30152", 52.0, False),
    "torche": ("3959", 12.0, False),
    "coupe": ("2343", 25.0, False),
}
FACES = ("sourire", "grand sourire", "sérieux", "surpris", "clin d'œil", "lisse")
EXTRAS = ("rien", "lunettes", "moustache", "barbe")
MOTIFS = ("rien", "boutons", "cœur", "étoile", "poche", "fermeture")

#: Relief des détails, en LDU : 0,4 mm, soit cinq couches de 0,08 mm ou deux largeurs de trait.
_RELIEF = 1.0
_SINK = 0.6
"""Enfoncement dans la pièce : le détail en fait partie, sans feuille d'air entre les deux."""
_HEAD_RADIUS = 13.0
_TORSO_FRONT = -10.0
#: Bas des pieds, le torse à l'origine.
_FEET = 72.0
_SHOULDER = (15.552, 9.0, 0.0)
#: Bras levé : l'accessoire est alors tenu droit.
_RAISED = 60.0

Polygon = Sequence[tuple[float, float]]
"""Polygone convexe (u, v), en LDU : u vers la droite de la figurine vue de face, v vers le bas."""

Surface = Callable[[float, float], tuple[float, float, float]]


class Minifig(BaseModel):
    """Choix d'une minifig. Les couleurs acceptent un nom français ou un code LDraw."""

    model_config = ConfigDict(extra="forbid")

    skin: str = "jaune"
    hair: str = "cheveux courts"
    hair_color: str = "marron"
    face: str = "sourire"
    extra: str = "rien"
    torso_color: str = "rouge"
    arms_color: str | None = None
    """Vide : comme le torse."""
    motif: str = "rien"
    text: str = Field("", max_length=3)
    """Lettres ou chiffres en relief sur le torse, à la place du motif."""
    hips_color: str | None = None
    legs_color: str = "bleu"
    tool: str = "aucun"
    tool_color: str = "gris foncé"
    stand: bool = True
    """Petite plaque sous les pieds."""

    @field_validator("text")
    @classmethod
    def _writable(cls, text: str) -> str:
        text = text.strip().upper()
        if lost := sorted(set(text) - set(_FONT)):
            raise ValueError(f"caractère non dessiné : {' '.join(lost)} (lettres et chiffres)")
        return text


def choices() -> dict[str, list[str]]:
    """Choix proposés, dans l'ordre."""
    return {
        "hair": list(HAIR),
        "face": list(FACES),
        "extra": list(EXTRAS),
        "motif": list(MOTIFS),
        "tool": list(TOOLS),
    }


def _check(wanted: Minifig) -> None:
    for name, known in choices().items():
        value = getattr(wanted, name)
        if value not in known:
            raise NotFoundError(f"choix inconnu : {value} (possibles : {', '.join(known)})")


def build(wanted: Minifig) -> tuple[list[Brick], dict[str, str]]:
    """Pièces placées, et pièces embarquées (tête et torse avec leur relief)."""
    import numpy as np

    _check(wanted)
    files: dict[str, str] = {}
    arms = wanted.arms_color or wanted.torso_color
    hips = wanted.hips_color or wanted.legs_color
    flat = np.eye(3)
    made: list[Brick] = []

    def add(
        part: str, color: str, at: Sequence[float] | np.ndarray, turn: np.ndarray, step: int
    ) -> None:
        x, y, z = (float(v) for v in at)
        numbers = (x, y - _FEET, z, *(float(v) + 0.0 for v in turn.ravel()))
        where: Transform = numbers  # type: ignore[assignment]
        made.append(Brick(part=part, color=resolve_color(color).code, step=step, transform=where))

    if wanted.stand:
        made.append(Brick(part="plate_2x3", color="gris foncé", x=-1, y=-1.5, z=-1, step=1))
    add("3816", wanted.legs_color, (0, 44, 0), flat, 1)
    add("3817", wanted.legs_color, (0, 44, 0), flat, 1)
    add("3815", hips, (0, 32, 0), flat, 1)

    chest = _torso_relief(wanted)
    torso = "973"
    if chest:
        torso = "bf-torse"
        files["bf-torse.dat"] = _file(
            "bf-torse",
            "Torse de minifig, motif en relief",
            "973",
            chest,
            _paint(wanted.torso_color),
        )
    add(torso, wanted.torso_color, (0, 0, 0), flat, 2)
    holds = TOOLS[wanted.tool]
    for side, part in ((-1, "3818"), (1, "3819")):
        raised = _RAISED if side < 0 and holds else 0.0
        shoulder, arm, hand_at, hand = _arm(side, raised)
        add(part, arms, shoulder, arm, 2)
        add("3820", wanted.skin, hand_at, hand, 2)
        if side < 0 and holds:
            add(holds[0], wanted.tool_color, *_held(hand_at, hand, holds[1], holds[2]), 4)

    features = _face(wanted)
    head = "3626c"
    if features:
        title = "Tête de minifig, visage en relief"
        files["bf-tete.dat"] = _file("bf-tete", title, head, features, _paint(wanted.skin))
        head = "bf-tete"
    add(head, wanted.skin, (0, -24, 0), flat, 3)
    if hair := HAIR[wanted.hair]:
        add(hair, wanted.hair_color, (0, -24, 0), flat, 3)
    return made, files


def _paint(color: str) -> int:
    """Noir ou blanc : ce qui se voit le mieux sur cette couleur."""
    return 0 if lightness(resolve_color(color).value) > 0.4 else 15


def _arm(side: int, raised: float) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Bras et main (``side`` −1 : à droite de la figurine), le bras levé vers l'avant."""
    import numpy as np

    shoulder = np.array([side * _SHOULDER[0], _SHOULDER[1], _SHOULDER[2]])
    arm = np.array([[0.985, side * 0.17, 0], [side * -0.17, 0.985, 0], [0, 0, 1.0]])
    hand = np.array(
        [
            [0.985, side * 0.12, side * -0.12],
            [side * -0.17, 0.696, -0.696],
            [0.0, 0.707, 0.707],
        ]
    )
    wrist = np.array([side * 23.69, 26.774, -9.898])
    if raised:
        angle = math.radians(raised)
        c, s = math.cos(angle), math.sin(angle)
        # Le bas (+Y) va vers l'avant (−Z).
        lift = np.array([[1, 0, 0], [0, c, s], [0, -s, c]])
        arm, hand = lift @ arm, lift @ hand
        wrist = shoulder + lift @ (wrist - shoulder)
    return shoulder, arm, wrist, hand


def _held(
    hand_at: np.ndarray, hand: np.ndarray, grip: float, down: bool
) -> tuple[np.ndarray, np.ndarray]:
    """Accessoire dont le manche (axe Y) passe dans la main, bien droit."""
    import numpy as np

    # Milieu de la pince d'une main 3820, dans son repère.
    palm = hand_at + hand @ np.array([0.0, -0.82, -9.9])
    turn = np.diag([1.0, -1.0, -1.0]) if down else np.eye(3)
    return palm - turn @ np.array([0.0, grip, 0.0]), turn


# --- Relief ----------------------------------------------------------------------------


def _file(name: str, title: str, base: str, prisms: list[np.ndarray], paint: int) -> str:
    """Pièce LDraw : la pièce d'origine et son relief, montré peint (l'impression ne l'est pas)."""
    lines = [
        f"0 {title}",
        f"0 Name: {name}.dat",
        "0 Author: Brick Factory",
        "0 BFC CERTIFY CCW",
        f"1 16 0 0 0 1 0 0 0 1 0 0 0 1 {base}.dat",
    ]
    for prism in prisms:
        for corner in prism:
            lines.append(f"3 {paint} " + " ".join(f"{v:.3f}" for v in corner.ravel()))
    return "\n".join(lines) + "\n"


def _prism(polygon: Polygon, inside: Surface, outside: Surface) -> np.ndarray:
    """Volume fermé entre deux copies d'un polygone convexe. Triangles (n × 3 × 3)."""
    import numpy as np

    low = [np.array(inside(u, v)) for u, v in polygon]
    high = [np.array(outside(u, v)) for u, v in polygon]
    count = len(polygon)
    faces = []
    for k in range(1, count - 1):
        faces.append((high[0], high[k], high[k + 1]))
        faces.append((low[0], low[k + 1], low[k]))
    for k in range(count):
        n = (k + 1) % count
        faces.append((low[k], low[n], high[n]))
        faces.append((low[k], high[n], high[k]))
    result = np.array(faces)
    # Faces tournées vers l'extérieur, quel que soit le sens du polygone.
    volume = np.einsum("ij,ij->i", result[:, 0], np.cross(result[:, 1], result[:, 2])).sum()
    turned: np.ndarray = result if volume > 0 else result[:, ::-1]
    return turned


def _on_head(polygons: list[Polygon]) -> list[np.ndarray]:
    """Dessin enroulé sur la tête ; (0, 0) est au milieu du visage."""

    def at(radius: float) -> Surface:
        def point(u: float, v: float) -> tuple[float, float, float]:
            turn = u / _HEAD_RADIUS
            return radius * math.sin(turn), 10.5 + v, -radius * math.cos(turn)

        return point

    return [_prism(p, at(_HEAD_RADIUS - _SINK), at(_HEAD_RADIUS + _RELIEF)) for p in polygons]


def _on_torso(polygons: list[Polygon]) -> list[np.ndarray]:
    """Dessin sur le devant du torse ; (0, 0) est au milieu de la poitrine."""

    def at(depth: float) -> Surface:
        return lambda u, v: (u, 15.0 + v, depth)

    front, back = _TORSO_FRONT - _RELIEF, _TORSO_FRONT + _SINK
    return [_prism(p, at(back), at(front)) for p in polygons]


def _disc(u: float, v: float, radius: float, tall: float = 1.0, sides: int = 14) -> Polygon:
    turns = [2 * math.pi * k / sides for k in range(sides)]
    return [(u + radius * math.cos(t), v + radius * tall * math.sin(t)) for t in turns]


def _stroke(points: Sequence[tuple[float, float]], width: float = 1.4) -> list[Polygon]:
    """Trait épais : un rectangle par segment, un rond à chaque point."""
    found: list[Polygon] = [_disc(u, v, width / 2, sides=8) for u, v in points]
    for (u0, v0), (u1, v1) in pairwise(points):
        length = math.hypot(u1 - u0, v1 - v0)
        du, dv = (v0 - v1) / length * width / 2, (u1 - u0) / length * width / 2
        found.append(
            [(u0 + du, v0 + dv), (u1 + du, v1 + dv), (u1 - du, v1 - dv), (u0 - du, v0 - dv)]
        )
    return found


def _arc(
    u: float, v: float, wide: float, tall: float, start: float, stop: float, count: int = 8
) -> list[tuple[float, float]]:
    turns = [math.radians(start + (stop - start) * k / count) for k in range(count + 1)]
    return [(u + wide * math.cos(t), v + tall * math.sin(t)) for t in turns]


def _face(wanted: Minifig) -> list[np.ndarray]:
    drawn: list[Polygon] = []
    face = wanted.face
    if face != "lisse":
        drawn.append(_disc(-4.6, -2.0, 1.5, 1.15))
        if face == "clin d'œil":
            drawn += _stroke(_arc(4.6, -1.4, 2.0, 1.2, 200, 340))
        else:
            drawn.append(_disc(4.6, -2.0, 1.5, 1.15))
    if face in ("sourire", "clin d'œil"):
        drawn += _stroke(_arc(0, 1.4, 5.0, 3.6, 25, 155))
    elif face == "grand sourire":
        drawn += _stroke(_arc(0, 1.6, 5.4, 4.6, 5, 175))
        drawn += _stroke([(-5.4, 2.0), (5.4, 2.0)])
    elif face == "sérieux":
        drawn += _stroke([(-3.6, 4.4), (3.6, 4.4)])
        drawn += _stroke([(-7.0, -5.6), (-2.8, -4.8)]) + _stroke([(2.8, -4.8), (7.0, -5.6)])
    elif face == "surpris":
        drawn += _stroke(_arc(0, 4.2, 1.9, 2.3, 0, 360, 12), 1.2)
        drawn += _stroke(_arc(-4.6, -4.6, 2.4, 1.4, 200, 340), 1.2)
        drawn += _stroke(_arc(4.6, -4.6, 2.4, 1.4, 200, 340), 1.2)
    if wanted.extra == "lunettes":
        for u in (-4.6, 4.6):
            drawn += _stroke(_arc(u, -2.0, 3.5, 3.1, 0, 360, 14), 1.1)
        drawn += _stroke([(-1.1, -2.4), (1.1, -2.4)], 1.1)
        drawn += _stroke([(-8.1, -2.4), (-15, -3.0)], 1.1) + _stroke([(8.1, -2.4), (15, -3.0)], 1.1)
    elif wanted.extra == "moustache":
        for side in (-1, 1):
            drawn.append(
                [(0, 1.0), (side * 3.2, 0.9), (side * 6.0, 2.8), (side * 3.0, 2.7), (0, 2.2)]
            )
    elif wanted.extra == "barbe":
        # Collier sous la bouche, d'une joue à l'autre.
        for k in range(12):
            edge = [(-13 + 26 * n / 12, 0.0) for n in (k, k + 1)]
            top = [7.2 - 7.0 * abs(u / 13) ** 2.5 for u, _ in edge]
            drawn.append(
                [(edge[0][0], top[0]), (edge[1][0], top[1]), (edge[1][0], 10.0), (edge[0][0], 10.0)]
            )
    return _on_head(drawn)


def _torso_relief(wanted: Minifig) -> list[np.ndarray]:
    drawn: list[Polygon] = []
    if wanted.text:
        drawn = _letters(wanted.text)
    elif wanted.motif == "boutons":
        drawn = [_disc(0, v, 1.3) for v in (-7, -2, 3, 8)]
        drawn += _stroke([(-6, -14), (-1.5, -10), (0, -12), (1.5, -10), (6, -14)], 1.2)
    elif wanted.motif == "cœur":
        drawn = [_disc(-2.6, -2, 2.9), _disc(2.6, -2, 2.9), [(-5.3, -0.9), (5.3, -0.9), (0, 5.2)]]
    elif wanted.motif == "étoile":
        for k in range(5):
            turn = math.radians(72 * k - 90)
            tip = (7 * math.cos(turn), 7 * math.sin(turn))
            side = [
                (
                    2.8 * math.cos(turn + sign * math.radians(36)),
                    2.8 * math.sin(turn + sign * math.radians(36)),
                )
                for sign in (1, -1)
            ]
            drawn.append([tip, side[0], (0, 0), side[1]])
    elif wanted.motif == "poche":
        drawn = _stroke([(2, -6), (9, -6), (9, 2), (5.5, 3.6), (2, 2), (2, -6)], 1.1)
        drawn += _stroke([(2, -4), (9, -4)], 1.1)
    elif wanted.motif == "fermeture":
        drawn = _stroke([(0, -13), (0, 14)], 1.0)
        drawn += [
            [(s * 0.4, v), (s * 2.2, v), (s * 2.2, v + 1.1), (s * 0.4, v + 1.1)]
            for n, v in enumerate(range(-12, 14, 2))
            for s in ((1,) if n % 2 else (-1,))
        ]
    return _on_torso(drawn)


#: Lettres de 5 × 7 points, une ligne par nombre binaire de 5 chiffres, du haut vers le bas.
_FONT = {
    char: tuple(int(row, 2) for row in rows.split())
    for char, rows in {
        "0": "01110 10001 10011 10101 11001 10001 01110",
        "1": "00100 01100 00100 00100 00100 00100 01110",
        "2": "01110 10001 00001 00110 01000 10000 11111",
        "3": "11110 00001 00001 01110 00001 00001 11110",
        "4": "00010 00110 01010 10010 11111 00010 00010",
        "5": "11111 10000 11110 00001 00001 10001 01110",
        "6": "00110 01000 10000 11110 10001 10001 01110",
        "7": "11111 00001 00010 00100 01000 01000 01000",
        "8": "01110 10001 10001 01110 10001 10001 01110",
        "9": "01110 10001 10001 01111 00001 00010 01100",
        "A": "01110 10001 10001 11111 10001 10001 10001",
        "B": "11110 10001 10001 11110 10001 10001 11110",
        "C": "01110 10001 10000 10000 10000 10001 01110",
        "D": "11110 10001 10001 10001 10001 10001 11110",
        "E": "11111 10000 10000 11110 10000 10000 11111",
        "F": "11111 10000 10000 11110 10000 10000 10000",
        "G": "01110 10001 10000 10111 10001 10001 01111",
        "H": "10001 10001 10001 11111 10001 10001 10001",
        "I": "01110 00100 00100 00100 00100 00100 01110",
        "J": "00111 00010 00010 00010 00010 10010 01100",
        "K": "10001 10010 10100 11000 10100 10010 10001",
        "L": "10000 10000 10000 10000 10000 10000 11111",
        "M": "10001 11011 10101 10101 10001 10001 10001",
        "N": "10001 11001 10101 10011 10001 10001 10001",
        "O": "01110 10001 10001 10001 10001 10001 01110",
        "P": "11110 10001 10001 11110 10000 10000 10000",
        "Q": "01110 10001 10001 10001 10101 10010 01101",
        "R": "11110 10001 10001 11110 10100 10010 10001",
        "S": "01111 10000 10000 01110 00001 00001 11110",
        "T": "11111 00100 00100 00100 00100 00100 00100",
        "U": "10001 10001 10001 10001 10001 10001 01110",
        "V": "10001 10001 10001 10001 10001 01010 00100",
        "W": "10001 10001 10001 10101 10101 11011 10001",
        "X": "10001 10001 01010 00100 01010 10001 10001",
        "Y": "10001 10001 01010 00100 00100 00100 00100",
        "Z": "11111 00001 00010 00100 01000 10000 11111",
    }.items()
}  # fmt: skip


def _letters(text: str) -> list[Polygon]:
    """Texte centré ; chaque ligne de points voisins fait un seul rectangle."""
    size = {1: 2.6, 2: 2.0, 3: 1.5}[len(text)]
    left = -(6 * len(text) - 1) * size / 2
    lap = 0.05  # les points se recouvrent un peu : une seule matière
    found: list[Polygon] = []
    for rank, char in enumerate(text):
        for row, bits in enumerate(_FONT[char]):
            column = 0
            while column < 5:
                run = 0
                while column + run < 5 and bits >> (4 - column - run) & 1:
                    run += 1
                if run:
                    u, v = left + (6 * rank + column) * size, (row - 3.5) * size
                    a, b = u - lap, u + run * size + lap
                    found.append(
                        [(a, v - lap), (b, v - lap), (b, v + size + lap), (a, v + size + lap)]
                    )
                column += run + 1
    return found


# --- Versions --------------------------------------------------------------------------


def require_library(library: LDrawLibrary | None) -> LDrawLibrary:
    if library is None:
        raise BrickFactoryError(
            "les pièces de minifig viennent de la bibliothèque LDraw : uv run bf setup ldraw"
        )
    return library


def create(store: Store, project: str, wanted: Minifig, library: LDrawLibrary | None) -> Version:
    """Enregistre la minifig comme nouvelle version d'un projet, créé au besoin."""
    from brick_factory import shapes

    library = require_library(library)
    bricks, files = build(wanted)
    try:
        found = store.project(project)
        if found.latest:
            shapes.require_bricks(store, store.version(found.id))
    except NotFoundError:
        found = store.create_project(project)
    model = place(found.name, bricks, library, library.root, files)
    note = f"Minifig : {wanted.hair}, {wanted.face}, torse {wanted.torso_color}"
    joined = {MINIFIG_FILE: wanted.model_dump_json(indent=1)}
    return store.add_version(found.id, model, model.to_ldraw(library), note, joined)


def load(store: Store, version: Version) -> Minifig | None:
    """Choix de cette minifig, ou ``None`` si la version n'en est pas une."""
    text = store.load_files(version, [MINIFIG_FILE]).get(MINIFIG_FILE)
    return Minifig.model_validate_json(text) if text else None
