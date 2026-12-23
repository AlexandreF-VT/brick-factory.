"""Plan de montage : sections, étapes, points de vue. C'est lui que la notice met en page.

Un modèle généré est découpé par couches ; un set importé garde les sous-ensembles et les
étapes de son auteur, redécoupés seulement s'ils sont trop gros ou impossibles à suivre.
Chaque étape est ensuite regardée : si une pièce nouvelle est cachée, on tourne le modèle.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable, Iterator, Sequence
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field

from brick_factory.checks.assembly import Assembly, assemble
from brick_factory.errors import BrickFactoryError
from brick_factory.instructions.meshes import MeshReader
from brick_factory.instructions.render import Canvas, Item, Renderer, View, screen_box
from brick_factory.instructions.sequence import (
    DIRECTIONS,
    Body,
    Placement,
    Space,
    assembly_order,
)
from brick_factory.instructions.structure import Node, matrices
from brick_factory.project.model import BrickModel
from brick_factory.sources.ldraw_geometry import LDrawLibrary, OverlayLibrary

if TYPE_CHECKING:
    import numpy as np

HOME = View()
#: Part visible en dessous de laquelle une pièce nouvelle est dite cachée.
MIN_VISIBLE = 0.12
#: Part visible qui suffit pour une pièce écartée.
_CLEAR = 0.45
#: Étapes de suite dans une vue tournée avant de revenir à la vue normale.
_SETTLE = 2
#: Finesse des images d'essai, en points par LDU.
_PROBE = 0.6
#: Au-delà, un groupe posé à part devient un chapitre.
_CHAPTER = 3
#: Genres de pièces différents dans une étape.
_MAX_KINDS = 4
#: Écart de hauteur admis entre les pièces d'une étape réunie (une brique), en LDU.
_MERGE_HEIGHT = 24.0
#: Écarts essayés pour montrer une pose avec une flèche, en LDU.
_LIFTS = (36.0, 72.0, 120.0, 200.0, 320.0)


class Step(BaseModel):
    pieces: list[int] = Field(default_factory=list)
    """Pièces posées une à une (rang dans le modèle, à partir de 0)."""
    subs: list[list[int]] = Field(default_factory=list)
    """Sous-ensembles posés : pièces de chaque exemplaire."""
    section: int | None = None
    """Section où ces sous-ensembles ont été montés."""
    direction: str = "top"
    """D'où viennent les pièces : top, bottom, front, back, left, right."""
    ways: list[str] = Field(default_factory=list)
    """De même geste par geste : chaque pièce, puis chaque sous-ensemble."""
    azimuth: float = HOME.azimuth
    elevation: float = HOME.elevation
    lift: float = 0.0
    """Écart, en LDU, entre les pièces dessinées et leur place (0 : dessinées en place).
    Une flèche montre alors le chemin."""
    number: int = 0
    doubt: str = ""
    """``path``, ``floating`` ou ``hidden`` : à vérifier par Alexandre."""

    @property
    def added(self) -> list[int]:
        return [*self.pieces, *(p for sub in self.subs for p in sub)]

    def moves(self) -> list[tuple[list[int], str]]:
        """Gestes de l'étape : pièces posées ensemble, et direction d'où elles viennent."""
        groups = [[p] for p in self.pieces] + self.subs
        return list(zip(groups, self.ways, strict=True))

    @property
    def view(self) -> View:
        return View(self.azimuth, self.elevation)


class Section(BaseModel):
    """Suite d'étapes montées ensemble : le modèle principal, ou un sous-ensemble."""

    name: str
    letter: str = ""
    """Repère d'un sous-ensemble (A, B…), vide pour le modèle principal."""
    count: int = 1
    """Exemplaires à monter."""
    matrix: list[float]
    """Repère du sous-ensemble dans le modèle (16 nombres, par lignes)."""
    steps: list[Step] = Field(default_factory=list)


class Plan(BaseModel):
    sections: list[Section]
    flow: list[tuple[int, int]]
    """Ordre de lecture : (section, étape)."""
    max_pieces: int = 6

    def label(self, section: int, step: int) -> str:
        """Nom d'une étape : « 12 », ou « A3 » dans un sous-ensemble."""
        return f"{self.sections[section].letter}{self.sections[section].steps[step].number}"

    def find(self, label: str) -> tuple[int, int]:
        wanted = label.strip().upper().replace(" ", "")
        for ref in self.flow:
            if self.label(*ref) == wanted:
                return ref
        raise BrickFactoryError(f"étape inconnue : {label} (exemples : 12, ou A3)")


class Adjustment(BaseModel):
    """Retouche demandée par Alexandre après relecture."""

    step: str = Field(description="Étape visée : « 12 », ou « A3 » dans le sous-ensemble A")
    action: Literal["split", "merge", "turn", "reset_view"] = Field(
        description="split : couper en deux ; merge : réunir avec la suivante ; "
        "turn : changer de vue ; reset_view : revenir à la vue normale"
    )
    azimuth: float | None = Field(None, description="turn : angle autour du modèle, en degrés")
    from_below: bool = Field(False, description="turn : regarder par-dessous")


class Scene:
    """Modèle prêt à être découpé et dessiné."""

    def __init__(self, model: BrickModel, library: LDrawLibrary) -> None:
        from brick_factory.parts.colors import palette

        self.model = model
        self.library = OverlayLibrary(library, model.embedded) if model.embedded else library
        self.matrices = matrices(model, library)
        self.meshes = MeshReader(self.library)
        self.palette = palette(library.root)
        self.renderer = Renderer(self.meshes, self.palette)
        self.assembly: Assembly = assemble(model, library)
        self.links = [(k.a, k.b) for k in self.assembly.links]

    def items(self, pieces: Sequence[int], frame: np.ndarray) -> list[Item]:
        """Pièces à dessiner, dans le repère ``frame``."""
        import numpy as np

        inverse = np.linalg.inv(frame)
        bricks = self.model.bricks
        return [
            Item(i, bricks[i].ldraw_id, bricks[i].color_code, inverse @ self.matrices[i])
            for i in pieces
        ]


def frame_of(section: Section) -> np.ndarray:
    import numpy as np

    return np.array(section.matrix, dtype=float).reshape(4, 4)


def make_plan(scene: Scene, root: Node | None = None, max_pieces: int = 6) -> Plan:
    """Découpe un modèle. ``root`` : sous-ensembles et étapes de l'auteur, s'ils sont connus."""
    planner = _Planner(scene, max_pieces)
    if root is None:
        planner.chapters([[i] for i in range(len(scene.model.bricks))], authored=False)
    else:
        planner.chapters(root.steps, authored=True)
    plan = Plan(sections=planner.sections, flow=planner.flow, max_pieces=max_pieces)
    number(plan)
    choose_views(scene, plan)
    return plan


Entry = int | Node


class _Planner:
    def __init__(self, scene: Scene, max_pieces: int) -> None:
        self.scene = scene
        self.max_pieces = max_pieces
        self.sections: list[Section] = []
        self.flow: list[tuple[int, int]] = []

    # --- Entrées ---------------------------------------------------------------

    def chapters(self, steps: Sequence[Sequence[Entry]], authored: bool) -> None:
        """Ce qui n'est pas relié (figurine à côté du véhicule) se monte séparément."""
        import numpy as np

        entries = [(n, e) for n, step in enumerate(steps) for e in step]
        owner = {p: k for k, (_, e) in enumerate(entries) for p in _pieces(e)}
        parent = list(range(len(entries)))

        def top(k: int) -> int:
            while parent[k] != k:
                parent[k] = parent[parent[k]]
                k = parent[k]
            return k

        for a, b in self.scene.links:
            parent[top(owner[a])] = top(owner[b])
        groups: dict[int, list[int]] = defaultdict(list)
        for k in range(len(entries)):
            groups[top(k)].append(k)
        chapters: list[list[int]] = []
        for group in sorted(groups.values(), key=lambda g: g[0]):
            size = sum(len(_pieces(entries[k][1])) for k in group)
            if chapters and size < _CHAPTER:
                chapters[-1] += group  # accessoire simplement posé
            else:
                chapters.append(group)
        for group in chapters:
            chosen: dict[int, list[Entry]] = defaultdict(list)
            for k in sorted(group):
                chosen[entries[k][0]].append(entries[k][1])
            content = list(chosen.values())
            if authored:
                content = _open_base(content)
            title = self.scene.model.title
            self.section(title, np.eye(4), content, authored, main=True)

    # --- Une section -----------------------------------------------------------

    def section(
        self,
        name: str,
        matrix: np.ndarray,
        steps: Sequence[Sequence[Entry]],
        authored: bool,
        *,
        main: bool = False,
        count: int = 1,
    ) -> int:
        """Ordonne et découpe ; les sous-ensembles sont ajoutés avant l'étape qui les pose."""
        import numpy as np

        inverse = np.linalg.inv(matrix)
        entries = [(n, e) for n, step in enumerate(steps) for e in step]
        pieces = [p for _, e in entries for p in _pieces(e)]
        local = {p: inverse @ self.scene.matrices[p] for p in pieces}
        known = self.scene.assembly.pieces
        space = Space({p: known[p].shape for p in pieces if p in known}, local)
        levels = [min(space.bottom(p) for p in _pieces(e)) for _, e in entries]
        tour = self._tour(entries, local, levels, authored)
        bodies = [
            Body(
                tuple(_pieces(e)),
                (float(n) if authored else 0.0, round(levels[k] / 2), float(tour[k])),
            )
            for k, (n, e) in enumerate(entries)
        ]
        order = assembly_order(bodies, self.scene.links, space, authored)

        index = len(self.sections)
        section = Section(name=name, count=count, matrix=matrix.ravel().tolist())
        self.sections.append(section)
        if not main:
            section.letter = "?"
        groups = list(self._chunks(order, entries, levels, local, authored))
        if not authored:
            groups = _merge_small(groups, lambda a, b: self._alike(a, b, entries, levels))
        for group in groups:
            step = Step(
                direction=group[0].direction,
                doubt=next((p.doubt for p in group if p.doubt), ""),
            )
            first = group[0].body
            if isinstance(first, tuple):  # bloc créé pour débloquer l'ordre
                inner = [[entries[k][1]] for k in first]
                step.subs = [[p for k in first for p in _pieces(entries[k][1])]]
                step.ways = [group[0].direction]
                step.section = self.section(f"{name} (bloc)", matrix, inner, False)
            elif isinstance(entries[first][1], Node):
                nodes = [entries[p.body][1] for p in group if isinstance(p.body, int)]
                twins = [n for n in nodes if isinstance(n, Node)]
                step.subs = [n.pieces() for n in twins]
                step.ways = [p.direction for p in group]
                node = twins[0]
                step.section = self.section(
                    node.name, node.matrix, node.steps, True, count=len(twins)
                )
            else:
                for g in group:
                    own = _pieces(entries[g.body][1]) if isinstance(g.body, int) else []
                    step.pieces += own
                    step.ways += [g.direction] * len(own)
            section.steps.append(step)
            self.flow.append((index, len(section.steps) - 1))
        return index

    def _tour(
        self,
        entries: Sequence[tuple[int, Entry]],
        local: dict[int, np.ndarray],
        levels: list[float],
        authored: bool,
    ) -> list[int]:
        """Rang dans chaque couche : du fond vers l'avant, de proche en proche."""
        import numpy as np

        if authored:
            return list(range(len(entries)))
        centers = np.array(
            [np.mean([self._center(p, local) for p in _pieces(e)], axis=0) for _, e in entries]
        )
        away = centers @ HOME.axes()[2]
        layers: dict[int, list[int]] = defaultdict(list)
        for k, level in enumerate(levels):
            layers[round(level / 2)].append(k)
        rank = [0] * len(entries)
        for layer in layers.values():
            left = set(layer)
            here = max(left, key=lambda k: (float(away[k]), -k))
            for n in range(len(layer)):
                rank[here] = n
                left.discard(here)
                if not left:
                    break
                spot = centers[here]
                # À distance égale, d'abord le fond : l'avant ne cache pas la suite.
                here = min(
                    left,
                    key=lambda k: (
                        float(np.abs(centers[k][:2] - spot[:2]).sum()) - 0.4 * float(away[k]),
                        k,
                    ),
                )
        return rank

    def _signature(self, node: Node) -> tuple[object, ...]:
        """Deux sous-ensembles de même signature se montent exactement pareil."""
        import numpy as np

        inverse = np.linalg.inv(node.matrix)
        bricks = self.scene.model.bricks
        return tuple(
            (bricks[p].ldraw_id, bricks[p].color_code,
             *np.round(inverse @ self.scene.matrices[p], 1).ravel().tolist())
            for p in node.pieces()
        )  # fmt: skip

    def _alike(
        self,
        first: list[Placement],
        second: list[Placement],
        entries: Sequence[tuple[int, Entry]],
        levels: list[float],
    ) -> bool:
        """Deux étapes de pièces qu'on peut poser ensemble sans les empiler."""
        both = [p.body for p in (*first, *second)]
        ranks = [k for k in both if isinstance(k, int) and not isinstance(entries[k][1], Node)]
        if len(ranks) < len(both) or len(ranks) > self.max_pieces:
            return False
        if first[0].direction != second[0].direction or any(p.doubt for p in (*first, *second)):
            return False
        heights = [levels[k] for k in ranks]
        if max(heights) - min(heights) > _MERGE_HEIGHT:
            return False
        ours = {p for q in first for k in _bodies(q) for p in _pieces(entries[k][1])}
        theirs = {p for q in second for k in _bodies(q) for p in _pieces(entries[k][1])}
        if any((a in ours and b in theirs) or (b in ours and a in theirs)
               for a, b in self.scene.links):  # fmt: skip
            return False
        bricks = self.scene.model.bricks
        return (
            len({(bricks[i].ldraw_id, bricks[i].color_code) for i in ours | theirs}) <= _MAX_KINDS
        )

    def _center(self, piece: int, local: dict[int, np.ndarray]) -> np.ndarray:
        matrix = local[piece]
        known = self.scene.assembly.pieces.get(piece)
        if known is None:
            return matrix[:3, 3]
        result: np.ndarray = matrix[:3, :3] @ known.shape.center + matrix[:3, 3]
        return result

    def _chunks(
        self,
        order: list[Placement],
        entries: Sequence[tuple[int, Entry]],
        levels: list[float],
        local: dict[int, np.ndarray],
        authored: bool,
    ) -> Iterator[list[Placement]]:
        """Coupe l'ordre en étapes : même endroit, même geste, peu de pièces."""
        import numpy as np

        bricks = self.scene.model.bricks

        def place(p: Placement) -> tuple[object, ...]:
            """Ce qui doit rester le même dans une étape."""
            if isinstance(p.body, tuple):
                return ("block", id(p))
            n, entry = entries[p.body]
            if isinstance(entry, Node):
                return ("sub", self._signature(entry), n)
            level = 0 if authored else round(levels[p.body] / 2)
            side = p.direction if p.direction in ("top", "bottom") else "side"
            return ("piece", side, level, authored and n)

        def kinds(group: list[Placement]) -> set[tuple[str, int]]:
            return {
                (bricks[i].ldraw_id, bricks[i].color_code)
                for p in group
                if isinstance(p.body, int)
                for i in _pieces(entries[p.body][1])
            }

        def center(p: Placement) -> np.ndarray:
            body = p.body if isinstance(p.body, int) else p.body[0]
            return np.mean([self._center(i, local) for i in _pieces(entries[body][1])], axis=0)

        runs: list[list[Placement]] = []
        for p in order:
            if runs and place(runs[-1][-1]) == place(p):
                runs[-1].append(p)
            else:
                runs.append([p])
        for run in runs:
            if place(run[0])[0] != "piece":
                yield run
                continue
            # L'auteur du set a pensé ses étapes : on ne coupe que les très grosses.
            limit = self.max_pieces + (4 if authored else 0)
            if len(run) <= limit and (authored or len(kinds(run)) <= _MAX_KINDS):
                yield run
                continue
            ideal = math.ceil(len(run) / math.ceil(len(run) / self.max_pieces))
            group: list[Placement] = []
            for n, p in enumerate(run):
                jump = bool(group) and float(np.abs(center(p) - center(group[-1])).max()) > 200
                full = len(group) >= ideal or len(kinds([*group, p])) > _MAX_KINDS
                if group and (full or (jump and len(group) > 1 and len(run) - n > 1)):
                    yield group
                    group = []
                group.append(p)
            if group:
                yield group


def _merge_small(
    groups: list[list[Placement]], alike: Callable[[list[Placement], list[Placement]], bool]
) -> list[list[Placement]]:
    """Réunit les étapes trop maigres quand la suite ne s'appuie pas dessus."""
    result: list[list[Placement]] = []
    for group in groups:
        if result and alike(result[-1], group):
            result[-1] = [*result[-1], *group]
        else:
            result.append(group)
    return result


def _bodies(placement: Placement) -> tuple[int, ...]:
    return placement.body if isinstance(placement.body, tuple) else (placement.body,)


def _pieces(entry: Entry) -> list[int]:
    return entry.pieces() if isinstance(entry, Node) else [entry]


def _open_base(steps: list[list[Entry]]) -> list[list[Entry]]:
    """Déplie le sous-ensemble qui sert de base : on construit dessus, on ne le pose pas.

    C'est celui qui fait plus de la moitié du modèle, sinon le tout premier.
    """
    while True:
        total = sum(len(_pieces(e)) for step in steps for e in step)
        nodes = [e for step in steps for e in step if isinstance(e, Node) and _is_upright(e)]
        base = next((n for n in nodes if 2 * len(n.pieces()) > total), None)
        first = steps[0][0]
        if base is None and first in nodes and isinstance(first, Node):
            alone = sum(isinstance(e, Node) and e.name == first.name for e in steps[0]) == 1
            base = first if alone else None
        if base is None:
            return steps
        rest = [[e for e in step if e is not base] for step in steps]
        steps = [step for step in (*base.steps, *rest) if step]


def _is_upright(node: Node) -> bool:
    return float(node.matrix[2, 2]) > 0.999


def number(plan: Plan) -> None:
    """Numérote : le modèle principal en continu, chaque sous-ensemble depuis 1."""
    main = 0
    letters: dict[int, str] = {}
    seen: dict[int, int] = defaultdict(int)
    for s, k in plan.flow:
        section = plan.sections[s]
        if section.letter:
            if s not in letters:
                letters[s] = _letter(len(letters))
                section.letter = letters[s]
            seen[s] += 1
            section.steps[k].number = seen[s]
        else:
            main += 1
            section.steps[k].number = main


def _letter(rank: int) -> str:
    """A, B… Z, AA, AB…"""
    text = ""
    rank += 1
    while rank:
        rank, rest = divmod(rank - 1, 26)
        text = chr(65 + rest) + text
    return text


# --- Points de vue -----------------------------------------------------------------


def _candidates(direction: str) -> list[View]:
    """Vues essayées, la préférée d'abord."""
    turns = (0, 90, 270, 180)
    above = [View(HOME.azimuth + t if t != 270 else HOME.azimuth - 90, HOME.elevation)
             for t in turns]  # fmt: skip
    below = [View(v.azimuth, -HOME.elevation) for v in above]
    return [*below, *above] if direction == "bottom" else [*above, *below]


def choose_views(scene: Scene, plan: Plan) -> None:
    """Garde la même vue tant qu'on voit les pièces nouvelles ; sinon tourne le modèle."""
    for section in plan.sections:
        _views_of(scene, section)
    scene.renderer.forget()


def _views_of(scene: Scene, section: Section) -> None:
    frame = frame_of(section)
    everything = scene.items([p for s in section.steps for p in s.added], frame)
    canvases: dict[View, tuple[Canvas, int]] = {}
    batches = [scene.items(step.added, frame) for step in section.steps]

    def seen(view: View, n: int) -> float:
        """Part visible de la pièce la moins visible de l'étape ``n``, dans cette vue."""
        if view not in canvases:
            blank = Canvas.around(
                scene.renderer, view, _probe_scale(scene, everything, view), everything, line=1.0
            )
            canvases[view] = (blank, 0)
        canvas, done = canvases[view]
        for batch in batches[done : n + 1]:
            canvas.add(batch)
        canvases[view] = (canvas, max(done, n + 1))
        step = section.steps[n]
        shares = canvas.visible(batches[n])
        return min(max(shares[p] for p in group) for group, _ in step.moves())

    current, away = HOME, 0
    for n, step in enumerate(section.steps):
        options = _candidates(step.direction)
        home_ok = step.direction != "bottom" and seen(HOME, n) >= MIN_VISIBLE
        stay_ok = seen(current, n) >= MIN_VISIBLE and (
            (current.elevation < 0) == (step.direction == "bottom")
        )
        if home_ok and (away >= _SETTLE or not stay_ok or current == HOME):
            chosen = HOME
        elif stay_ok:
            chosen = current
        else:
            scores = {view: seen(view, n) for view in options}
            fine = [v for v in options if scores[v] >= 2 * MIN_VISIBLE]
            chosen = fine[0] if fine else max(options, key=lambda v: scores[v])
        away = 0 if chosen == HOME else away + 1
        current = chosen
        step.azimuth, step.elevation = chosen.azimuth, chosen.elevation
        hidden = seen(chosen, n) < MIN_VISIBLE
        if n and (hidden or step.subs or not {"top", "bottom"} >= set(step.ways)):
            _lift(scene, section, step, batches[:n], everything)


def _lift(
    scene: Scene, section: Section, step: Step, before: list[list[Item]], everything: list[Item]
) -> None:
    """Écarte les pièces nouvelles juste assez pour les voir venir."""
    canvas = Canvas.around(
        scene.renderer,
        step.view,
        _probe_scale(scene, everything, step.view),
        everything,
        line=1.0,
        margin=260,
    )
    for batch in before:
        canvas.add(batch)
    best = 0.0
    for distance in _LIFTS:
        trial = canvas.copy()
        items = scene.items(step.added, frame_of(section))
        moved = lifted(items, step, distance)
        trial.add(moved)
        shares = trial.visible(moved)
        seen = min(max(shares[p] for p in group) for group, _ in step.moves())
        if seen > best + 0.05:
            best, step.lift = seen, distance
        if seen >= _CLEAR:
            break
    if best < MIN_VISIBLE and not step.doubt:
        step.doubt = "hidden"


def lifted(items: Sequence[Item], step: Step, distance: float) -> list[Item]:
    """Pièces écartées de leur place, du côté d'où elles viennent."""
    ways = {p: way for group, way in step.moves() for p in group}
    result = []
    for item in items:
        matrix = item.matrix.copy()
        matrix[:3, 3] += offset(ways[item.key], distance)
        result.append(Item(item.key, item.ldraw_id, item.color, matrix))
    return result


def offset(direction: str, distance: float) -> np.ndarray:
    import numpy as np

    _, axis, sign = next(d for d in DIRECTIONS if d[0] == direction)
    result = np.zeros(3)
    result[axis] = sign * distance
    return result


def _probe_scale(scene: Scene, items: Sequence[Item], view: View) -> float:
    low, high = screen_box(scene.meshes, items, view)
    return min(_PROBE, 900 / max(float((high - low).max()), 1.0))


# --- Relecture ---------------------------------------------------------------------


def adjust(plan: Plan, changes: Sequence[Adjustment]) -> list[str]:
    """Applique les retouches ; les numéros visés sont ceux de la notice actuelle."""
    targets = [(change, plan.find(change.step)) for change in changes]
    # De la fin vers le début : une coupe ne décale pas les étapes encore à traiter.
    order = {ref: n for n, ref in enumerate(plan.flow)}
    report = []
    for change, (s, k) in sorted(targets, key=lambda t: -order[t[1]]):
        section = plan.sections[s]
        step = section.steps[k]
        if change.action == "split":
            if len(step.pieces) < 2:
                raise BrickFactoryError(f"étape {change.step} : une seule pose, rien à couper")
            half = (len(step.pieces) + 1) // 2
            rest = step.model_copy(
                update={"pieces": step.pieces[half:], "ways": step.ways[half:]}, deep=True
            )
            step.pieces, step.ways = step.pieces[:half], step.ways[:half]
            section.steps.insert(k + 1, rest)
            _reflow(plan, s, k, 1)
            report.append(f"étape {change.step} coupée en deux")
        elif change.action == "merge":
            following = section.steps[k + 1] if k + 1 < len(section.steps) else None
            if following is None or step.subs or following.subs:
                raise BrickFactoryError(
                    f"étape {change.step} : pas de suite à réunir (fin, ou pose d'un sous-ensemble)"
                )
            step.pieces += following.pieces
            step.ways += following.ways
            step.lift = max(step.lift, following.lift)
            del section.steps[k + 1]
            _reflow(plan, s, k, -1)
            report.append(f"étape {change.step} réunie avec la suivante")
        else:
            view = HOME
            if change.action == "turn":
                azimuth = change.azimuth
                if azimuth is None:
                    azimuth = step.azimuth if change.from_below else step.azimuth + 90
                view = View(azimuth, -HOME.elevation if change.from_below else HOME.elevation)
            step.azimuth, step.elevation = view.azimuth, view.elevation
            step.doubt = "" if step.doubt == "hidden" else step.doubt
            report.append(f"vue de l'étape {change.step} changée")
    number(plan)
    return report[::-1]


def _reflow(plan: Plan, section: int, step: int, shift: int) -> None:
    """Met l'ordre de lecture à jour après l'ajout (+1) ou le retrait (−1) d'une étape."""
    flow: list[tuple[int, int]] = []
    for s, k in plan.flow:
        if s != section or k <= step:
            flow.append((s, k))
            if (s, k) == (section, step) and shift > 0:
                flow.append((s, k + 1))
        elif shift > 0:
            flow.append((s, k + 1))
        elif k > step + 1:
            flow.append((s, k - 1))
    plan.flow = flow


# --- Rejeu ---------------------------------------------------------------------------


class Replay(BaseModel):
    """Notice rejouée : chaque pièce posée une fois, reliée, par un chemin libre."""

    pieces: int
    placed: int
    steps: int
    missing: list[int] = Field(default_factory=list)
    repeated: list[int] = Field(default_factory=list)
    floating: list[str] = Field(default_factory=list)
    """Étapes qui posent une pièce reliée à rien."""
    blocked: list[str] = Field(default_factory=list)
    """Étapes où une pièce est gênée, dans la direction annoncée, par une autre : deux formes
    exactes."""
    unsure: list[str] = Field(default_factory=list)
    """De même quand l'une est mesurée dans LDraw (clip, roue, charnière) : à vérifier."""
    hidden: list[str] = Field(default_factory=list)
    """Étapes où une pièce nouvelle ne se voit pas."""

    @property
    def ok(self) -> bool:
        return not (self.missing or self.repeated or self.floating or self.blocked or self.hidden)


def replay(scene: Scene, plan: Plan) -> Replay:
    """Rejoue la notice sans rien reprendre des calculs qui l'ont faite, sauf les vues."""
    import numpy as np

    joined: dict[int, set[int]] = defaultdict(set)
    for a, b in scene.links:
        joined[a].add(b)
        joined[b].add(a)
    result = Replay(pieces=len(scene.model.bricks), placed=0, steps=len(plan.flow))
    count: dict[int, int] = defaultdict(int)
    known = scene.assembly.pieces
    for s, section in enumerate(plan.sections):
        inverse = np.linalg.inv(frame_of(section))
        inside = [p for step in section.steps for p in step.added]
        space = Space(
            {p: known[p].shape for p in inside if p in known},
            {p: inverse @ scene.matrices[p] for p in inside},
        )
        bottoms = {p: space.bottom(p) for p in inside}
        done: set[int] = set()
        base = None
        for k, step in enumerate(section.steps):
            label = plan.label(s, k)
            if not section.letter:
                for p in step.added:
                    count[p] += 1
            if base is None:
                base = min(bottoms[p] for p in step.added)
            after = done | set(step.added)
            held = [p for p in after if p in done or bottoms[p] <= base + 1.5 or not joined[p]]
            reached, stack = set(held), list(held)
            while stack:
                for m in joined[stack.pop()] & after:
                    if m not in reached:
                        reached.add(m)
                        stack.append(m)
            if not done:
                reached |= _largest(after, joined)
            if after - reached:
                result.floating.append(label)
            hits = _obstacles(space, step, done)
            if any(space.exact(*pair) for pair in hits):
                result.blocked.append(label)
            elif hits:
                result.unsure.append(label)
            if step.doubt == "hidden":
                result.hidden.append(label)
            done = after
    result.placed = sum(count.values())
    result.missing = [p + 1 for p in range(result.pieces) if not count[p]]
    result.repeated = sorted(p + 1 for p, n in count.items() if n > 1)
    return result


def _largest(pieces: set[int], joined: dict[int, set[int]]) -> set[int]:
    best: set[int] = set()
    left = set(pieces)
    while left:
        start = left.pop()
        group, stack = {start}, [start]
        while stack:
            for m in joined[stack.pop()] & left:
                left.discard(m)
                group.add(m)
                stack.append(m)
        best = max(best, group, key=len)
    return best


def _obstacles(space: Space, step: Step, done: set[int]) -> list[tuple[int, int]]:
    """(pièce posée, pièce qui la gêne) dans la direction annoncée par l'étape."""
    ways = {name: (axis, sign) for name, axis, sign in DIRECTIONS}
    return [
        (p, q)
        for group, direction in step.moves()
        for p in group
        for q in done
        if space.blocks(p, q, *ways[direction])
    ]
