"""Solidité d'un set géant une fois monté : tient-il debout, et les briques tiennent-elles ?

Trois questions, trois calculs :

1. **Les emboîtements.** La structure est découpée en blocs de quelques centaines de briques.
   On cherche, comme dans ``stability``, une répartition des efforts qui équilibre chaque bloc
   et tire le moins sur les tenons. Une section n'est reliée à sa voisine du même étage par
   rien : elles se touchent, sans plus. Seuls les étages se tiennent, par leurs tenons.
2. **L'armature** (au-dessus de 2 m, ou si les briques seules ne suffisent pas). Le mât et les
   bras en acier doivent porter **tout** le poids et la poussée sans compter sur les briques.
3. **Le renversement**, avec la largeur du socle et le lest nécessaires.

Ce sont des calculs de prédimensionnement. Ils ne remplacent pas la note d'un ingénieur
structure, obligatoire en pratique dès que du public passe à côté.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from brick_factory.checks.stability import STUD_HOLD_G
from brick_factory.engine.giant import CELL, CELL_G, STOREY, Body, neighbours

if TYPE_CHECKING:
    import numpy as np

G = 9.81
Place = Literal["intérieur", "extérieur"]

# --- Hypothèses ----------------------------------------------------------------------------

#: Retenue d'un tenon, en newtons (mesure publiée, voir ``stability``).
STUD_N = STUD_HOLD_G / 1000 * G
#: Collée, une brique tient bien mieux. Dix fois plus : hypothèse, à mesurer sur nos pièces.
GLUE = 10.0
#: Effort de côté qu'un tenon supporte avant de céder, en newtons. Hypothèse prudente.
_SIDE_N = 10.0
#: Joint vertical à l'intérieur d'une section, par cellule (8 mm de profondeur, une brique de
#: haut) : ce que tiennent les briques qui le traversent avant de se déboîter. Réglé sur le
#: calcul brique par brique de huit consoles de 6 à 26 cm (``tests/test_giant.py``).
_SEAM_N = STUD_N
#: Écrasement d'un tenon de côté (8 × 8 mm) : 4 226 N mesurés pour une vraie brique 2×2, divisés
#: par 4 tenons, puis par 4 parce que les nôtres sont imprimées.
CRUSH_N = 4226 / 4 / 4

#: Salons (Messe Frankfurt, règles techniques 2026, § 4.1) : poussée en kN/m² jusqu'à 4 m, puis
#: au-dessus, et choc de 1 kN à 1 m du sol.
_INDOOR = (0.125, 0.063)
_BUMP_N, _BUMP_M = 1000.0, 1.0
#: Jusqu'à 2 m, sans bousculade : l'objet doit tenir penché de 10°, critère usuel des appareils.
_TILT = math.tan(math.radians(10))
#: Dehors : forfait, à remplacer par le vent du lieu.
_OUTDOOR = 0.8
#: Coefficients de sécurité : poids, poussée, renversement.
DEAD, LIVE, TIPPING = 1.35, 1.5, 1.5
#: Part de la retenue des tenons à ne pas dépasser : l'ABS se relâche avec le temps.
SAFE_LOAD = 0.5
#: Faux aplomb du mât.
_LEAN = 1 / 200
STEEL_MPA, STEEL_E = 235.0, 210_000.0
#: Au-delà, l'armature est toujours demandée : une chute blesserait quelqu'un.
FRAME_ABOVE_M = 2.0
#: Plancher d'un logement (1,5 kN/m²), en kg/m².
HOME_FLOOR = 150.0
#: Au-delà, le calcul d'équilibre dépasse la minute.
MAX_BLOCKS = 1400
#: Marge sur la charge moyenne d'un appui, et charge minimale prévue (kg).
_SUPPORT_SHARE, _SUPPORT_KG = 3.0, 10.0
_ROUNDS = 4


# --- Tubes ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Tube:
    """Tube rond en acier S235, dimensions courantes du commerce (EN 10255, EN 10219)."""

    outer: float
    wall: float

    @property
    def area(self) -> float:
        return math.pi / 4 * (self.outer**2 - (self.outer - 2 * self.wall) ** 2)

    @property
    def inertia(self) -> float:
        return math.pi / 64 * (self.outer**4 - (self.outer - 2 * self.wall) ** 4)

    @property
    def modulus(self) -> float:
        return self.inertia / (self.outer / 2)

    @property
    def kg_per_m(self) -> float:
        return self.area * 7.85e-3

    @property
    def name(self) -> str:
        return f"Ø {self.outer:g} × {self.wall:g} mm".replace(".", ",")


TUBES = tuple(
    Tube(*size)
    for size in (
        (26.9, 2.6), (33.7, 2.6), (42.4, 2.6), (48.3, 3.2), (60.3, 3.2), (76.1, 3.6),
        (88.9, 4.0), (114.3, 5.0), (139.7, 5.0), (168.3, 6.0), (219.1, 6.3),
    )
)  # fmt: skip


@dataclass
class Bars:
    """Bras d'un même tube."""

    tube: str
    count: int
    metres: float


@dataclass
class Cut:
    """Un bras à couper et à fixer au mât."""

    height_m: float
    angle: float
    """En degrés, vu de dessus, 0 vers la droite, 90 vers le fond."""
    length_cm: float
    tube: str
    rods: list[tuple[float, float]]
    """Tiges : distance au mât, puis hauteur par rapport au bras (négative : dessous), en cm."""


@dataclass
class Frame:
    """Armature : un mât sur un socle lesté, des bras jusqu'aux parois, des tiges verticales."""

    mast: str
    mast_m: float
    arms: list[Bars]
    rods: int
    rods_m: float
    support_kg: float
    """Charge prévue à chaque point d'appui."""
    weight_kg: float
    stress: float
    """Part de la limite de l'acier employée par le mât."""
    sway_mm: float
    """Déplacement du sommet sous la poussée."""
    cuts: list[Cut] = field(default_factory=list)


Structure = Literal["briques", "colle", "armature", "armature et colle"]


@dataclass
class Solidity:
    """Bilan d'un montage."""

    structure: Structure
    holds: bool
    load: float | None
    """Effort du tenon le plus chargé (1 = il lâche), ou ``None`` si le calcul n'aboutit pas."""
    crush: float
    """Part de la résistance à l'écrasement, tout en bas."""
    tipping: float
    """Moment qui retient / moment qui renverse : 1,5 au moins."""
    push_kg: float
    """Poussée horizontale prise en compte."""
    base_m: float
    """Côté du socle ; 0 : posé directement au sol."""
    ballast_kg: float
    floor_kg_m2: float
    frame: Frame | None = None
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


# --- Poussée --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Push:
    force_n: float
    moment_nm: float


def push(body: Body, place: Place) -> Push:
    """Poussée la plus défavorable : courant d'air, vent ou bousculade (non majorée)."""
    import numpy as np

    rise = CELL[2] / 1000
    heights = (np.arange(body.size[2]) + 0.5) * rise
    if place == "intérieur":
        pressure = np.where(heights <= 4, _INDOOR[0], _INDOOR[1]) * 1000
    else:
        pressure = np.full(len(heights), _OUTDOOR * 1000)
    worst = Push(0.0, 0.0)
    for width in body.frontage:
        slices = pressure * np.asarray(width) * CELL[0] / 1000 * rise
        found = Push(float(slices.sum()), float((slices * heights).sum()))
        if found.moment_nm > worst.moment_nm:
            worst = found
    height = body.size_m[2]
    if height <= FRAME_ABOVE_M:
        weight = body.weight_kg * G
        middle = (float(body.cells[:, 2].mean()) + 0.5) * rise
        bump = Push(weight * _TILT / LIVE, weight * _TILT * middle / LIVE)
    else:
        bump = Push(_BUMP_N, _BUMP_N * _BUMP_M)
    return bump if bump.moment_nm > worst.moment_nm else worst


# --- Blocs ------------------------------------------------------------------------------------


@dataclass
class Blocks:
    """Structure découpée en blocs, et leurs faces communes."""

    owner: np.ndarray
    """Bloc de chaque cellule."""
    mass: np.ndarray
    """kg."""
    center: np.ndarray
    """Mètres."""
    faces: list[Faces]
    ground: Faces


@dataclass
class Faces:
    """Faces communes perpendiculaires à un axe. ``a`` : bloc du côté bas, ``b`` : l'autre."""

    axis: int
    a: np.ndarray
    b: np.ndarray
    count: np.ndarray
    """Tenons (face horizontale) ou cellules de joint (face verticale)."""
    bonded: np.ndarray
    """Même section : des briques passent d'un bloc à l'autre."""
    corners: np.ndarray
    """faces × 4 × 3 : points où passent les efforts, en mètres."""


def blocks(body: Body, across: int = 16, up: int = STOREY) -> Blocks:
    """``across`` : côté d'un bloc, en tenons ; ``up`` : hauteur, en briques."""
    import numpy as np

    cells = body.cells
    key = np.stack(
        [body.section, cells[:, 0] // across, cells[:, 1] // across, cells[:, 2] // up], axis=1
    )
    owner = np.unique(key, axis=0, return_inverse=True)[1].reshape(-1)
    number = np.bincount(owner)
    size = np.array(CELL) / 1000
    middle = (cells + 0.5) * size
    center = np.stack([np.bincount(owner, middle[:, k]) / number for k in range(3)], axis=1)
    faces = []
    for axis in range(3):
        pairs = neighbours(cells, body.size, axis)
        pairs = pairs[owner[pairs[:, 0]] != owner[pairs[:, 1]]]
        if not len(pairs):
            continue
        points = middle[pairs[:, 0]].copy()
        points[:, axis] += size[axis] / 2
        ends = np.stack([owner[pairs[:, 0]], owner[pairs[:, 1]]], axis=1)
        found, rank = np.unique(ends, axis=0, return_inverse=True)
        one = np.stack([np.bincount(rank.reshape(-1), body.section[pairs[:, k]]) for k in (0, 1)])
        faces.append(_faces(axis, found, rank.reshape(-1), points, one[0] == one[1]))
    low = np.flatnonzero(cells[:, 2] == 0)
    points = middle[low].copy()
    points[:, 2] = 0
    found, rank = np.unique(owner[low], return_inverse=True)
    ends = np.stack([found, found], axis=1)
    ground = _faces(2, ends, rank.reshape(-1), points, np.zeros(len(found), dtype=bool))
    return Blocks(owner, number * CELL_G / 1000, center, faces, ground)


def _faces(
    axis: int, ends: np.ndarray, rank: np.ndarray, points: np.ndarray, bonded: np.ndarray
) -> Faces:
    """Chaque face devient un rectangle de même étendue, aux quatre coins chargés."""
    import numpy as np

    count = np.bincount(rank)
    mean = np.stack([np.bincount(rank, points[:, k]) / count for k in range(3)], axis=1)
    u, v = (k for k in range(3) if k != axis)
    half = np.zeros_like(mean)
    for k in (u, v):
        spread = np.bincount(rank, (points[:, k] - mean[rank, k]) ** 2) / count
        # Une seule rangée de tenons garde un petit bras de levier (voir ``stability``).
        half[:, k] = np.maximum(np.sqrt(3 * spread), 0.3 * CELL[0] / 1000)
    corners = np.repeat(mean[:, None, :], 4, axis=1)
    for n, (i, j) in enumerate(((1, 1), (-1, -1), (1, -1), (-1, 1))):
        corners[:, n, u] += i * half[:, u]
        corners[:, n, v] += j * half[:, v]
    return Faces(axis, ends[:, 0], ends[:, 1], count, bonded, corners)


# --- Équilibre ---------------------------------------------------------------------------------


@dataclass
class Balance:
    load: float | None
    """Effort du tenon le plus chargé ; ``None`` : calcul non abouti."""
    tips: bool
    per_block: np.ndarray
    """Effort de la face la plus chargée de chaque bloc."""


def balance(
    made: Blocks,
    *,
    hold: float = 1.0,
    supports: np.ndarray | None = None,
    support_n: float = 0.0,
    sideways: float = 0.0,
    way: int = 0,
    fixed: bool = False,
    weak_spots: bool = False,
    time_limit: float = 150.0,
) -> Balance:
    """Meilleure répartition des efforts.

    Cherche d'ordinaire la plus petite charge possible du tenon le plus chargé. Avec
    ``weak_spots``, laisse tous les tenons aller jusqu'à ``SAFE_LOAD`` et compte ce qui dépasse,
    face par face : c'est là qu'il faut un renfort, et nulle part ailleurs.

    ``hold`` : retenue par rapport à un simple emboîtement (colle). ``supports`` : blocs portés
    par un bras, chacun jusqu'à ``support_n``. ``sideways`` : poussée horizontale, en part du
    poids, le long de l'axe ``way``. ``fixed`` : le premier rang s'emboîte dans un socle.
    """
    import numpy as np
    from scipy.optimize import linprog
    from scipy.sparse import coo_matrix

    total = len(made.mass)
    force = float(made.mass.mean()) * G  # unité de force : un bloc moyen
    length = 0.1
    rows: list[np.ndarray] = []
    cols: list[np.ndarray] = []
    values: list[np.ndarray] = []
    cost: list[np.ndarray] = []
    free: list[np.ndarray] = []
    used = 0

    def add(points: np.ndarray, way: int, on: np.ndarray, by: np.ndarray | None, price: float,
            sign: float = 1.0, both: bool = False) -> np.ndarray:  # fmt: skip
        """Une inconnue par point : force le long de ``way`` sur ``on``, l'inverse sur ``by``."""
        nonlocal used
        column = np.arange(used, used + len(points))
        used += len(points)
        for block, side in ((on, sign), (by, -sign)):
            if block is None:
                continue
            arm = (points - made.center[block]) / length
            u, v = (way + 1) % 3, (way + 2) % 3
            # r × F, pour une force unité le long de ``way``.
            for row, value in (
                (way, np.ones(len(points))),
                (3 + u, arm[:, v]),
                (3 + v, -arm[:, u]),
            ):
                rows.append(block * 6 + row)
                cols.append(column)
                values.append(side * value)
        cost.append(np.full(len(points), price))
        free.append(np.full(len(points), both))
        return column

    limits: list[tuple[np.ndarray, np.ndarray, np.ndarray]] = []
    """Inconnues, retenue, faces : la somme ne dépasse pas charge × retenue."""
    ends: list[np.ndarray] = []

    def limit(columns: list[np.ndarray], capacity: np.ndarray, who: np.ndarray) -> None:
        limits.append((np.stack(columns, axis=1), capacity / force, first + who))

    first = 0  # rang de la première face de cet axe
    for faces in made.faces:
        ends.append(np.stack([faces.a, faces.b], axis=1))
        everyone = np.arange(len(faces.a))
        sides = [k for k in range(3) if k != faces.axis]
        if faces.axis == 2:
            firm, pull = everyone, faces.count * STUD_N * hold
            slide = {k: faces.count * _SIDE_N for k in sides}
        else:
            firm = np.flatnonzero(faces.bonded)
            pull = faces.count * _SEAM_N * hold
            slide = {k: pull for k in sides}
        for n in range(4):
            add(faces.corners[:, n], faces.axis, faces.b, faces.a, 1e-5)
            if len(firm):
                spot = faces.corners[firm, n]
                column = add(spot, faces.axis, faces.a[firm], faces.b[firm], 1e-4)
                limit([column], pull[firm] / 4, firm)
        for n in (0, 1):  # deux coins opposés suffisent à tenir aussi une torsion
            for k in sides if len(firm) else []:
                spot = faces.corners[firm, n]
                pair = [
                    add(spot, k, faces.b[firm], faces.a[firm], 1e-4, sign) for sign in (1.0, -1.0)
                ]
                limit(pair, slide[k][firm] / 2, firm)
        first += len(faces.a)
    ground = made.ground
    feet = np.arange(len(ground.a))
    ends.append(np.stack([ground.a, ground.b], axis=1))
    lifted = []
    for n in range(4):
        add(ground.corners[:, n], 2, ground.a, None, 0.0)
        pulled = add(ground.corners[:, n], 2, ground.a, None, 1e-4 if fixed else 50.0, -1.0)
        if fixed:
            limit([pulled], ground.count * STUD_N * hold / 4, feet)
        else:
            lifted.append(pulled)
        for k in (0, 1):
            add(ground.corners[:, n], k, ground.a, None, 1e-5, both=True)
    upper = np.full(used, np.inf)
    lower = np.where(np.concatenate(free), -np.inf, 0.0)
    if supports is not None and len(supports):
        for k in range(3):
            column = add(made.center[supports], k, supports, None, 0.0, both=True)
            most = support_n / force * (1.0 if k == 2 else 0.5)
            upper = np.append(upper, np.full(len(column), most))
            lower = np.append(lower, np.full(len(column), -most))

    # Dernières inconnues : la charge commune, ou le dépassement de chaque face.
    extra = first + len(feet) if weak_spots else 1
    equal = coo_matrix(
        (np.concatenate(values), (np.concatenate(rows), np.concatenate(cols))),
        shape=(total * 6, used + extra),
    ).tocsr()
    wanted = np.zeros(total * 6)
    wanted[2::6] = made.mass * G / force
    wanted[way::6] -= sideways * made.mass * G / force
    bound_rows, bound_cols, bound_values, at = [], [], [], 0
    for stacked, capacity, who in limits:
        line = at + np.arange(len(stacked))
        for column in stacked.T:
            bound_rows.append(line)
            bound_cols.append(column)
            bound_values.append(np.ones(len(line)) / capacity)
        bound_rows.append(line)
        bound_cols.append(used + (who if weak_spots else np.zeros(len(line), int)))
        bound_values.append(-np.ones(len(line)))
        at += len(stacked)
    if at == 0:  # un seul bloc : rien à déboîter
        return Balance(0.0, False, np.zeros(total))
    bound = coo_matrix(
        (np.concatenate(bound_values), (np.concatenate(bound_rows), np.concatenate(bound_cols))),
        shape=(at, used + extra),
    ).tocsr()
    result = linprog(
        np.append(np.concatenate(cost), np.ones(extra)),
        A_ub=bound,
        b_ub=np.full(at, SAFE_LOAD if weak_spots else 0.0),
        A_eq=equal,
        b_eq=wanted,
        bounds=np.stack(
            [np.append(lower, np.zeros(extra)), np.append(upper, np.full(extra, np.inf))], axis=1
        ),
        method="highs-ipm",
        options={"time_limit": time_limit},
    )
    per_block = np.zeros(total)
    if result.x is None or not result.success:
        return Balance(None, False, per_block)
    faced = np.concatenate(ends)
    share = np.zeros(len(faced))
    for stacked, capacity, who in limits:
        np.maximum.at(share, who, result.x[stacked].sum(axis=1) / capacity)
    for side in faced.T:
        np.maximum.at(per_block, side, share)
    tips = bool(lifted) and float(result.x[np.concatenate(lifted)].sum()) > 1e-3 * float(
        wanted[2::6].sum()
    )
    return Balance(float(share.max()), tips, per_block)


# --- Bilan ---------------------------------------------------------------------------------------


def assess(body: Body, structure: Structure, place: Place) -> tuple[Solidity, Blocks, np.ndarray]:
    """Calcule un montage, en ajoutant des bras là où les briques lâcheraient.

    Renvoie aussi les blocs et l'effort de chacun, pour les montrer en couleur.
    """
    glued = "colle" in structure
    hold = GLUE if glued else 1.0
    for across in (16, 32, 64, 10_000):
        made = blocks(body, across)
        if len(made.mass) <= MAX_BLOCKS:
            break
    shove = push(body, place)
    if structure.startswith("armature"):
        found, efforts = _framed(body, made, structure, hold, shove)
    else:
        found, efforts = _bare(body, made, structure, hold, shove)
    if found.load is None:
        found.problems.append("l'effort des tenons n'a pas pu être calculé")
    elif found.load > SAFE_LOAD * 1.01:
        found.problems.append(
            f"un emboîtement porte {found.load:.0%} de ce qu'il retient ({SAFE_LOAD:.0%} au plus)"
        )
    if found.crush > 1:
        found.problems.append("les briques du bas s'écraseraient")
    if found.tipping < TIPPING * 0.999:
        found.problems.append("une poussée peut le renverser")
    found.holds = not found.problems
    found.warnings += _warnings(body, found, place, glued)
    return found, made, efforts


def _ground_crush(body: Body) -> float:
    studs = int((body.cells[:, 2] == 0).sum())
    return DEAD * body.weight_kg * G / max(1, studs) / CRUSH_N


def _bare(
    body: Body, made: Blocks, structure: Structure, hold: float, shove: Push
) -> tuple[Solidity, np.ndarray]:
    """Briques seules, posées au sol, ou emboîtées dans un socle plus large s'il le faut."""
    import numpy as np

    weight = float(made.mass.sum()) * G
    center = (made.center * made.mass[:, None]).sum(axis=0) / made.mass.sum()
    ground = (body.cells[body.cells[:, 2] == 0][:, :2] + 0.5) * CELL[0] / 1000
    low, high = ground.min(axis=0) - 0.004, ground.max(axis=0) + 0.004
    lever = float(min((center[:2] - low).min(), (high - center[:2]).min()))
    need = TIPPING * shove.moment_nm / (0.9 * weight)
    base = 0.0
    if lever < need:
        base = math.ceil(2 * need * 20) / 20
        lever = base / 2
    # Même moment au pied qu'une poussée majorée, répartie comme le poids.
    sideways = LIVE * shove.moment_nm / (weight * float(center[2]))
    load: float | None = 0.0
    efforts = np.zeros(len(made.mass))
    for share, way in ((0.0, 0), (sideways, 0), (-sideways, 0), (sideways, 1), (-sideways, 1)):
        one = balance(made, hold=hold, sideways=share, way=way, fixed=base > 0, weak_spots=True)
        if one.load is None:
            load = None
            break
        assert load is not None
        load = max(load, one.load)
        efforts = np.maximum(efforts, one.per_block)
        if one.tips:
            lever = 0.0
        if load > 2 * SAFE_LOAD or one.tips:
            break  # inutile d'aller plus loin
    area = base**2 if base else float(np.prod(high - low))
    found = Solidity(
        structure, False, load, _ground_crush(body), 0.9 * weight * lever / shove.moment_nm,
        LIVE * shove.force_n / G, base, 0.0, weight / G / area,
    )  # fmt: skip
    return found, efforts


def _framed(
    body: Body, made: Blocks, structure: Structure, hold: float, shove: Push
) -> tuple[Solidity, np.ndarray]:
    """Armature en acier : elle prend toute la poussée, et le poids de ce qui dépasse."""
    import numpy as np

    from brick_factory.engine.giant import reach

    mast = body.mast
    assert mast is not None
    weight = float(made.mass.sum())
    for turn in range(_ROUNDS):
        supports = _supported(body, made)
        support_kg = max(_SUPPORT_KG, _SUPPORT_SHARE * weight / max(1, len(supports)))
        one = balance(made, hold=hold, supports=supports, support_n=support_kg * G, weak_spots=True)
        if one.load is None or one.load <= SAFE_LOAD * 1.01 or turn == _ROUNDS - 1:
            break
        weak = np.flatnonzero(one.per_block > SAFE_LOAD * 1.01)
        weak = weak[~np.isin(weak, supports)]
        spots = [_heart(body, made, int(block)) for block in weak]
        if not spots or not reach(body, np.array(spots)):
            break
    frame, base, ballast, tipping = _steel(body, weight, support_kg, shove)
    total = weight + frame.weight_kg + ballast
    found = Solidity(
        structure, False, one.load, _ground_crush(body), tipping, LIVE * shove.force_n / G,
        base, ballast, total / base**2, frame,
    )  # fmt: skip
    if frame.stress > 1:
        found.problems.append("aucun tube courant ne suffit pour le mât dans la place libre")
    return found, one.per_block


def _heart(body: Body, made: Blocks, block: int) -> np.ndarray:
    """Cellule au milieu d'un bloc."""
    import numpy as np

    cells = body.cells[made.owner == block]
    result: np.ndarray = cells[((cells - cells.mean(axis=0)) ** 2).sum(axis=1).argmin()]
    return np.asarray(result)


def _supported(body: Body, made: Blocks) -> np.ndarray:
    """Blocs que touche un bras ou une tige."""
    import numpy as np

    assert body.mast is not None
    spots = {c for arm in body.mast.arms for c in (arm.cell, *arm.rods)}
    if not spots:
        return np.zeros(0, dtype=int)
    steps = np.array([(body.size[1] + 1) * (body.size[2] + 1), body.size[2] + 1, 1], dtype=np.int64)
    flat = body.cells.astype(np.int64) @ steps
    wanted = np.array(sorted(spots), dtype=np.int64) @ steps
    found = np.minimum(np.searchsorted(flat, wanted), len(flat) - 1)
    return np.unique(made.owner[found[flat[found] == wanted]])


def _steel(
    body: Body, bricks_kg: float, support_kg: float, shove: Push
) -> tuple[Frame, float, float, float]:
    """Choisit les tubes, le socle et le lest. Les briques ne sont qu'un poids."""
    import numpy as np

    mast = body.mast
    assert mast is not None
    bars: dict[str, Bars] = {}
    cuts = []
    rods = rods_m = 0.0
    arms_kg = 0.0
    for arm in mast.arms:
        length = arm.length_mm / 1000
        places = [length] if arm.cell not in arm.rods else []
        drops = []
        for x, y, z in arm.rods:
            away, drop = math.hypot(x - mast.x, y - mast.y) * CELL[0], (z - arm.level) * CELL[2]
            places.append(away / 1000)
            drops.append((round(away / 10, 1), round(drop / 10, 1)))
            rods += 1
            rods_m += abs(drop) / 1000
        force = DEAD * support_kg * G
        moment = sum(force * place for place in places) * 1000  # N·mm
        tube = next((t for t in TUBES if _arm_holds(t, moment, length * 1000)), TUBES[-1])
        height = round((arm.level + 0.5) * CELL[2] / 1000, 2)
        cuts.append(Cut(height, round(arm.angle, 1), round(length * 100, 1), tube.name, drops))
        group = bars.setdefault(tube.name, Bars(tube.name, 0, 0.0))
        group.count += 1
        group.metres = round(group.metres + length, 2)
        arms_kg += tube.kg_per_m * length
    arms_kg += rods_m * 0.4  # tige filetée M8
    mast_m = mast.top * CELL[2] / 1000
    centers = (body.cells[:, :2].mean(axis=0) - np.array([mast.x, mast.y])) * CELL[0] / 1000
    aside = float(np.hypot(*centers))
    best, stress, sway = TUBES[-1], math.inf, math.inf
    for tube in TUBES:
        if tube.outer / 2 + 10 > mast.room_mm:
            break
        found = _mast_stress(tube, mast_m, bricks_kg + arms_kg, aside, shove)
        if found[0] < stress:
            best, (stress, sway) = tube, found
        if stress <= 1 and sway <= mast_m * 1000 / 150:
            break
    frame_kg = arms_kg + best.kg_per_m * mast_m
    frame = Frame(
        best.name, round(mast_m, 2), sorted(bars.values(), key=lambda b: b.tube), int(rods),
        round(rods_m, 1), round(support_kg, 1), round(frame_kg), round(stress, 2), round(sway),
        sorted(cuts, key=lambda c: (c.height_m, c.angle)),
    )  # fmt: skip
    # Socle carré sous le mât : on élargit d'abord, on leste ensuite.
    tall = body.size_m[2]
    dead = 0.9 * (bricks_kg + frame_kg) * G
    upset = shove.moment_nm + (bricks_kg + frame_kg) * G * aside
    foot = body.cells[body.cells[:, 2] == 0][:, :2]
    around = 2 * float(np.abs(foot + 0.5 - np.array([mast.x, mast.y])).max()) * CELL[0] / 1000
    base = max(around, 0.25 * tall)
    while 2 * TIPPING * upset / base - dead > 0.5 * dead and base < 0.4 * tall:
        base += 0.05
    base = math.ceil(base * 20 - 1e-6) / 20
    ballast = max(0.0, 2 * TIPPING * upset / base - dead) / G
    ballast = math.ceil(ballast / 10) * 10
    return frame, base, float(ballast), (dead + ballast * G) * base / 2 / upset


def _arm_holds(tube: Tube, moment: float, length: float) -> bool:
    """Résistance, et flèche d'au plus 1/150 de la longueur (N·mm et mm)."""
    bend = moment * length / (3 * STEEL_E * tube.inertia)
    return moment / tube.modulus <= STEEL_MPA and bend <= length / 150


def _mast_stress(
    tube: Tube, height_m: float, load_kg: float, aside_m: float, shove: Push
) -> tuple[float, float]:
    """Part de la limite de l'acier au pied du mât, et déplacement du sommet (mm)."""
    weight = DEAD * (load_kg + tube.kg_per_m * height_m) * G
    length = height_m * 1000
    buckling = math.pi**2 * STEEL_E * tube.inertia / (2 * length) ** 2
    if weight >= 0.9 * buckling:
        return math.inf, math.inf
    at = min(1.0, shove.moment_nm / shove.force_n / height_m) * length
    sway = shove.force_n * at**2 * (3 * length - at) / (6 * STEEL_E * tube.inertia)
    lean = aside_m * 1000 + _LEAN * length
    moment = (LIVE * shove.moment_nm * 1000 + weight * lean) / (1 - weight / buckling)
    return (weight / tube.area + moment / tube.modulus) / STEEL_MPA, sway


def _warnings(body: Body, found: Solidity, place: Place, glued: bool) -> list[str]:
    height = body.size_m[2]
    notes = []
    if height > FRAME_ABOVE_M:
        notes.append(
            "Prédimensionnement seulement : avant de monter, faire vérifier l'armature, le socle "
            "et les fixations par un ingénieur structure, surtout si du public passe à côté."
        )
    if height > FRAME_ABOVE_M and found.floor_kg_m2 > HOME_FLOOR:
        notes.append(
            f"Pèse {found.floor_kg_m2:.0f} kg/m² sur le sol ; un plancher de logement est prévu "
            f"pour {HOME_FLOOR:.0f} : dalle sur terre-plein, ou avis d'un professionnel."
        )
    if place == "extérieur":
        notes.append(
            "Dehors, le vent est compté pour un forfait de 80 kg/m² : à remplacer par celui du "
            "lieu. L'ABS jaunit et se fragilise au soleil."
        )
    if glued:
        notes.append(
            "La tenue d'un joint collé est une hypothèse (dix fois un emboîtement) : à mesurer "
            "sur nos briques avant de s'y fier."
        )
    notes.append(
        "Retenue d'un tenon : valeur mesurée sur de vraies LEGO. La remplacer par celle de nos "
        "briques après la calibration."
    )
    return notes
