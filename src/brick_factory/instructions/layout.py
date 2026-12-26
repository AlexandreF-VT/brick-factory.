"""Mise en page de la notice : quelles étapes sur quelle page, à quelle échelle, et le PDF.

L'échelle est la même du début à la fin d'un lot (ou de la notice, quand elle n'en a pas) : le
modèle grandit parce qu'on y ajoute des pièces, pas parce que l'image change de taille. Elle
diminue au lot suivant si le modèle l'exige, comme d'un sachet à l'autre chez LEGO. Les mesures
se font avant de dessiner ; les images sont ensuite produites page par page.
"""

from __future__ import annotations

import io
import itertools
import math
import re
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from brick_factory.errors import BrickFactoryError
from brick_factory.instructions.plan import (
    HOME,
    Plan,
    Scene,
    Section,
    Step,
    frame_of,
    lifted,
    offset,
)
from brick_factory.instructions.render import (
    SS,
    Canvas,
    Item,
    Picture,
    View,
    item_boxes,
    screen_box,
)
from brick_factory.parts.nominal import LDU_MM

if TYPE_CHECKING:
    import numpy as np

MM = 72 / 25.4
#: Formats de page en points, toujours en paysage.
FORMATS = {
    "A4": (297 * MM, 210 * MM),
    "A5": (210 * MM, 148 * MM),
    "screen": (320 * MM, 180 * MM),
}
#: Points d'image par point typographique (200 points par pouce).
DENSITY = 200 / 72
#: Grandeur nature, en points typographiques par LDU.
REAL_SIZE = LDU_MM * MM
_MAX_SCALE = 0.95 * REAL_SIZE
#: Plus petite échelle encore lisible (un tenon = 3,4 mm).
_MIN_SCALE = 0.42 * REAL_SIZE
_PARTS_SCALE = 0.55 * REAL_SIZE
#: Réduction d'image admise pour garder plusieurs étapes sur une page.
_TOLERANCE = 0.88
#: À partir de ce nombre de pièces, la notice est découpée en lots : les sachets de LEGO.
_LOTS_FROM = 120
_LOT_SIZE = 80

PAGE = "#EDF3F8"
PANEL = "#FFF3D1"
PANEL_EDGE = "#E3B341"
BOX = "#FFFFFF"
BOX_EDGE = "#9FB4C4"
INK = "#1D2B36"
SOFT = "#6B7F8E"
#: Teintes possibles du contour des pièces nouvelles : la plus éloignée du modèle gagne.
_ACCENTS = ("#FF5A00", "#E5007E", "#00A2FF", "#7AC600")

Rgb = tuple[int, int, int]


@dataclass(frozen=True)
class PartLine:
    """Une ligne de liste de pièces : « 2× » cette pièce."""

    ldraw_id: str
    color: int
    count: int
    name: str


@dataclass
class Cell:
    section: int
    step: int
    x: float = 0
    y: float = 0
    """Coin haut gauche, compté depuis le haut de la page."""
    width: float = 0
    height: float = 0


@dataclass
class Page:
    kind: str
    """``cover``, ``lot``, ``steps``, ``parts`` ou ``final``."""
    cells: list[Cell] = field(default_factory=list)
    lines: list[PartLine] = field(default_factory=list)
    total: int = 0
    """Lignes de l'inventaire entier, dont cette page montre une partie."""
    lot: int = 0
    pieces: int = 0
    """Pièces du lot entier."""


@dataclass
class Booklet:
    path: Path
    pages: int
    steps: int
    lots: int
    bags: list[int]
    """Rang, dans l'ordre de lecture, de la première étape de chaque lot (un sachet)."""
    step_pages: dict[str, int]
    """Page de chaque étape, par nom d'étape."""


def write_pdf(
    scene: Scene,
    plan: Plan,
    path: Path,
    page_format: str = "A4",
    progress: Callable[[int, int], None] | None = None,
) -> Booklet:
    """Écrit la notice. ``progress`` reçoit (pages faites, pages en tout)."""
    if page_format not in FORMATS:
        raise BrickFactoryError(f"format inconnu : {page_format} ({', '.join(FORMATS)})")
    return _Writer(scene, plan, path, FORMATS[page_format]).write(progress)


class _Writer:
    def __init__(self, scene: Scene, plan: Plan, path: Path, size: tuple[float, float]) -> None:
        self.scene = scene
        self.plan = plan
        self.path = path
        self.width, self.height = size
        #: Les textes et marges sont dessinés pour l'A4.
        self.unit = min(self.width / FORMATS["A4"][0], self.height / FORMATS["A4"][1])
        self.margin = 26 * self.unit
        self.gap = 14 * self.unit
        self._lot_top = self.margin + 88 * self.unit
        self.accent = _accent(scene)
        self._parts: dict[object, Picture] = {}
        self._canvases: dict[tuple[int, View, float], tuple[Canvas, int]] = {}
        self._everything: dict[int, list[Item]] = {}
        self._boxes: dict[tuple[int, int], tuple[np.ndarray, np.ndarray]] = {}
        self._grown: dict[tuple[int, View], tuple[np.ndarray, np.ndarray]] = {}
        self._scales: dict[tuple[int, int], float] = {}
        self._lot_of: dict[tuple[int, int], int] = {}
        self.pdf: Any = None

    # --- Déroulé ---------------------------------------------------------------

    def write(self, progress: Callable[[int, int], None] | None) -> Booklet:
        from reportlab import rl_config
        from reportlab.pdfgen.canvas import Canvas as Pdf

        rl_config.useA85 = 0  # images en binaire : fichier plus petit, écrit plus vite
        pages = self.pages()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Écrit à côté puis renommé : une notice interrompue ne remplace pas la précédente.
        draft = self.path.with_name(f".{self.path.name}.tmp")
        self.pdf = Pdf(str(draft), pagesize=(self.width, self.height), pageCompression=1)
        self.pdf.setTitle(f"{self.scene.model.title} : notice de montage")
        self.pdf.setAuthor("Brick Factory")
        draw = {
            "cover": self._cover,
            "lot": self._lot,
            "steps": self._steps,
            "parts": self._parts_page,
            "final": self._final,
        }
        step_pages = {}
        done = 0
        for number, page in enumerate(pages, start=1):
            self._background(PAGE if page.kind != "cover" else "#DCE8F1")
            draw[page.kind](page)
            for cell in page.cells:
                step_pages[self.plan.label(cell.section, cell.step)] = number
            done += len(page.cells)
            if page.kind != "cover":
                self._footer(number, done / max(len(self.plan.flow), 1))
            self.pdf.showPage()
            if progress is not None:
                progress(number, len(pages))
        self.pdf.save()
        draft.replace(self.path)
        starts = {lot: n for n, lot in reversed(list(enumerate(self._lot_of.values())))}
        bags = sorted(starts.values())
        return Booklet(self.path, len(pages), len(self.plan.flow), len(bags), bags, step_pages)

    def pages(self) -> list[Page]:
        lots = self._lots()
        self._lot_of = {ref: n for n, flow in enumerate(lots) for ref in flow}
        pages = [Page("cover")]
        for number, flow in enumerate(lots, start=1):
            if len(lots) > 1:
                added = [
                    p
                    for s, k in flow
                    if not self.plan.sections[s].letter
                    for p in self.plan.sections[s].steps[k].added
                ]
                lines = self.part_lines(added)
                for part in self._sheets(lines, self._lot_top):
                    pages.append(
                        Page("lot", lines=part, total=len(lines), lot=number, pieces=len(added))
                    )
            pages += self._paginate(flow)
        lines = self.part_lines(range(len(self.scene.model.bricks)))
        for sheet in self._sheets(lines, self.margin):
            pages.append(Page("parts", lines=sheet, total=len(lines)))
        return [*pages, Page("final")]

    def _lots(self) -> list[list[tuple[int, int]]]:
        """Lots d'une centaine de pièces, coupés seulement entre deux poses principales."""
        lots: list[list[tuple[int, int]]] = [[]]
        total = len(self.scene.model.bricks)
        if total < _LOTS_FROM:
            return [list(self.plan.flow)]
        size = total / round(total / _LOT_SIZE)
        placed = 0
        for s, k in self.plan.flow:
            lots[-1].append((s, k))
            section = self.plan.sections[s]
            if section.letter:
                continue
            placed += len(section.steps[k].added)
            if placed >= size * len(lots) and total - placed > size / 3:
                lots.append([])
        return [lot for lot in lots if lot]

    # --- Échelles et mesures -----------------------------------------------------

    def items(self, section: int) -> list[Item]:
        if section not in self._everything:
            found = self.plan.sections[section]
            pieces = [p for step in found.steps for p in step.added]
            self._everything[section] = self.scene.items(pieces, frame_of(found))
        return self._everything[section]

    def _body(self) -> tuple[float, float]:
        """Place utile d'une page."""
        return self.width - 2 * self.margin, self.height - 2 * self.margin - 12 * self.unit

    def scale(self, section: int, step: int) -> float:
        """Points par LDU, les mêmes pour toutes les étapes d'une section dans un lot."""
        lot = self._lot_of.get((section, step), 0)
        if (section, lot) not in self._scales:
            size = self._largest(section, lot)
            width, height = self._body()
            header, side = 92 * self.unit, 46 * self.unit
            page = min((width - side) / size[0], (height - header) / size[1])
            half = min(((width - self.gap) / 2 - side) / size[0], (height - header) / size[1])
            if self.plan.sections[section].letter:
                quarter = min(((width - self.gap) / 2 - side - 20 * self.unit) / size[0],
                              ((height - self.gap) / 2 - 60 * self.unit) / size[1])  # fmt: skip
                usual = min((self.scale(s, k) for s, part in enumerate(self.plan.sections)
                             if not part.letter for k in self._steps_in(s, lot)),
                            default=_MIN_SCALE)  # fmt: skip
                found = min(_MAX_SCALE, max(quarter, min(half, _MIN_SCALE)), usual * 1.6)
            else:
                found = min(_MAX_SCALE, max(half, min(page, _MIN_SCALE)))
            self._scales[section, lot] = _step_down(min(found, page))
        return self._scales[section, lot]

    def _steps_in(self, section: int, lot: int) -> list[int]:
        """Étapes de cette section qui tombent dans ce lot."""
        steps = range(len(self.plan.sections[section].steps))
        return [k for k in steps if self._lot_of.get((section, k), 0) == lot]

    def _largest(self, section: int, lot: int) -> tuple[float, float]:
        """Plus grande image de la section dans ce lot, en LDU."""
        sizes = [self._box(section, k) for k in self._steps_in(section, lot)]
        return (
            max(float((high - low)[0]) for low, high in sizes) + 8,
            max(float((high - low)[1]) for low, high in sizes) + 8,
        )

    def _box(self, section: int, step: int) -> tuple[np.ndarray, np.ndarray]:
        """Encombrement de l'image d'une étape, pièces écartées comprises."""
        import numpy as np

        if (section, step) not in self._boxes:
            steps = self.plan.sections[section].steps
            now = steps[step]
            before = sum(len(s.added) for s in steps[:step])
            items = self.items(section)
            fresh = items[before : before + len(now.added)]
            low, high = (side[before + len(fresh) - 1] for side in self._growth(section, now.view))
            if now.lift:
                a, b = screen_box(self.scene.meshes, lifted(fresh, now, now.lift), now.view)
                low, high = np.minimum(low, a), np.maximum(high, b)
            self._boxes[section, step] = low, high
        return self._boxes[section, step]

    def _growth(self, section: int, view: View) -> tuple[np.ndarray, np.ndarray]:
        """Encombrement du modèle après la pose de chaque pièce, dans cette vue."""
        import numpy as np

        if (section, view) not in self._grown:
            lows, highs = item_boxes(self.scene.meshes, self.items(section), view)
            self._grown[section, view] = (
                np.minimum.accumulate(lows, axis=0),
                np.maximum.accumulate(highs, axis=0),
            )
        return self._grown[section, view]

    # --- Listes de pièces --------------------------------------------------------

    def part_lines(self, pieces: Sequence[int], times: int = 1) -> list[PartLine]:
        bricks = self.scene.model.bricks
        counts = Counter((bricks[p].ldraw_id, bricks[p].color_code) for p in pieces)
        names = {bricks[p].ldraw_id: bricks[p].name for p in pieces}
        lines = [PartLine(i, c, n * times, names[i]) for (i, c), n in counts.items()]
        return sorted(
            lines, key=lambda line: (self._sort(line.color), -self._area(line), line.ldraw_id)
        )

    def _sort(self, color: int) -> float:
        value = self.scene.renderer.color(color).value
        return sum(int(value[i : i + 2], 16) for i in (1, 3, 5)) + color / 1e6

    def _area(self, line: PartLine) -> float:
        low, high = screen_box(self.scene.meshes, [_lone(line)], HOME)
        return float((high - low).prod())

    def _part_scale(self, line: PartLine, limit: float) -> tuple[float, View, bool]:
        """Échelle, vue, et « grandeur nature » (axes, à comparer à la vraie pièce)."""
        if _axle_length(self._title(line)):
            view = View(0, 22)
            low, high = screen_box(self.scene.meshes, [_lone(line)], view)
            if float((high - low)[0]) * REAL_SIZE <= limit:
                return REAL_SIZE, view, True
        low, high = screen_box(self.scene.meshes, [_lone(line)], HOME)
        width = max(float((high - low)[0]), 1.0)
        tall = max(float((high - low)[1]), 1.0)
        base = _PARTS_SCALE * max(self.unit, 0.8)
        return min(base, limit / width, 0.75 * limit / tall), HOME, False

    def _title(self, line: PartLine) -> str:
        return self.scene.library.title(line.ldraw_id) or line.name

    def part_picture(self, line: PartLine, limit: float) -> tuple[Picture, bool]:
        scale, view, real = self._part_scale(line, limit)
        key = (line.ldraw_id, line.color, round(scale, 4), view)
        if key not in self._parts:
            item = _lone(line)
            canvas = Canvas.around(
                self.scene.renderer, view, scale * DENSITY * SS, [item], line=self._line(scale)
            )
            canvas.add([item])
            self._parts[key] = canvas.picture()
        return self._parts[key], real

    @staticmethod
    def _line(scale: float) -> float:
        """Épaisseur des arêtes : plus fine quand le modèle est petit."""
        return SS * (0.75 + 0.75 * min(scale / REAL_SIZE, 1.0))

    def _entries(self, section: Section, step: Step) -> list[tuple[Any, int]]:
        """Ce que l'étape demande de prendre : pièces, et sous-ensemble déjà monté."""
        lines = self.part_lines(step.pieces, section.count)
        found: list[tuple[Any, int]] = [(line, line.count) for line in lines]
        if step.section is not None:
            found.append((step.section, len(step.subs)))
        return found

    def _entry_picture(self, entry: Any, limit: float) -> tuple[Picture, bool]:
        if isinstance(entry, PartLine):
            return self.part_picture(entry, limit)
        items = self.items(entry)
        low, high = screen_box(self.scene.meshes, items, HOME)
        size = high - low
        scale = min(_PARTS_SCALE, limit / float(size[0]), 0.62 * limit / float(size[1]))
        key = ("sub", entry, round(scale, 4))
        if key not in self._parts:
            canvas = Canvas.around(
                self.scene.renderer, HOME, scale * DENSITY * SS, items, line=self._line(scale)
            )
            canvas.add(items)
            self._parts[key] = canvas.picture()
        return self._parts[key], False

    def _box_layout(
        self, entries: Sequence[tuple[Any, int]], width: float
    ) -> tuple[list[tuple[Any, int, Picture, bool, float, float]], float, float]:
        """Place les pièces en lignes. Renvoie les positions et la taille du cadre."""
        u = self.unit
        pad, label = 8 * u, 13 * u
        limit = min(150 * u, width - 2 * pad)
        placed: list[tuple[Any, int, Picture, bool, float, float]] = []
        x, y, row, right = pad, pad, 0.0, 0.0
        line: list[tuple[Any, int, Picture, bool, float]] = []

        def close() -> None:
            nonlocal y
            for entry, count, picture, real, left in line:
                # Pièces alignées par le bas, au-dessus de leur nombre.
                placed.append(
                    (entry, count, picture, real, left, y + row - picture.size[1] / DENSITY)
                )
            y += row + label + 4 * u

        for entry, count in entries:
            picture, real = self._entry_picture(entry, limit)
            w, h = (v / DENSITY for v in picture.size)
            w = max(w, 24 * u)
            if line and x + w > width - pad:
                close()
                line, x, row = [], pad, 0.0
            line.append((entry, count, picture, real, x))
            x += w + 12 * u
            right, row = max(right, x - 12 * u + pad), max(row, h)
        close()
        return placed, right, y

    # --- Pagination ----------------------------------------------------------------

    def _grid(self, columns: int, rows: int) -> tuple[float, float]:
        width, height = self._body()
        return (width - (columns - 1) * self.gap) / columns, (height - (rows - 1) * self.gap) / rows

    def _paginate(self, flow: Sequence[tuple[int, int]]) -> list[Page]:
        """Jusqu'à quatre étapes par page, tant que chacune tient dans sa case."""
        pages: list[Page] = []
        at = 0
        while at < len(flow):
            for columns, rows in ((2, 2), (3, 1), (2, 1), (1, 1)):
                group = flow[at : at + columns * rows]
                width, height = self._grid(columns, rows)
                full = len(group) == columns * rows
                alone = columns * rows == 1
                if alone or (full and all(self._fits(ref, width, height) for ref in group)):
                    break
            page = Page("steps")
            for n, (s, k) in enumerate(group):
                column, line = n % columns, n // columns
                page.cells.append(
                    Cell(
                        s,
                        k,
                        self.margin + column * (width + self.gap),
                        self.margin + line * (height + self.gap),
                        width,
                        height,
                    )
                )
            pages.append(page)
            at += len(group)
        return pages

    def _fits(self, ref: tuple[int, int], width: float, height: float) -> bool:
        return self._room(ref, width, height)[4] >= _TOLERANCE

    def _room(
        self, ref: tuple[int, int], width: float, height: float
    ) -> tuple[float, float, float, float, float]:
        """Zone de l'image dans la case (x, y, largeur, hauteur) et réduction nécessaire."""
        s, k = ref
        u = self.unit
        section = self.plan.sections[s]
        inset = 10 * u if section.letter else 0.0
        width, height = width - 2 * inset, height - 2 * inset
        low, high = self._box(s, k)
        size = (high - low) * self.scale(s, k) + 6 * u
        entries = self._entries(section, section.steps[k])
        _, box_width, box_height = self._box_layout(entries, width * 0.92)
        number = 46 * u
        choices = [
            # Sous le cadre de pièces, à droite du numéro.
            (number, box_height + 6 * u, width - number, height - box_height - 6 * u),
            # À droite du cadre, sur toute la hauteur.
            (box_width + 8 * u, 0.0, width - box_width - 8 * u, height),
        ]
        best = max(
            ((*c, min(1.0, c[2] / float(size[0]), c[3] / float(size[1]))) for c in choices
             if c[2] > 0 and c[3] > 0),
            key=lambda c: c[4],
        )  # fmt: skip
        return best[0] + inset, best[1] + inset, best[2], best[3], best[4]

    # --- Dessin des pages ------------------------------------------------------------

    def _steps(self, page: Page) -> None:
        self._panels(page.cells)
        for cell in page.cells:
            self._draw_step(cell)

    def _panels(self, cells: Sequence[Cell]) -> None:
        """Fond coloré derrière les étapes d'un sous-ensemble ; filets entre les autres."""
        u = self.unit
        for cell in cells:
            if self.plan.sections[cell.section].letter:
                self._rounded(cell.x, cell.y, cell.width, cell.height, PANEL, PANEL_EDGE, 9 * u)
        for a, b in itertools.pairwise(cells):
            plain = not (
                self.plan.sections[a.section].letter or self.plan.sections[b.section].letter
            )
            if plain and abs(a.y - b.y) < 1:
                x = b.x - self.gap / 2
                self._line_at(x, a.y + 8 * u, x, a.y + a.height - 8 * u, "#C9D7E1", 1.0 * u)

    def _draw_step(self, cell: Cell) -> None:
        u = self.unit
        section = self.plan.sections[cell.section]
        step = section.steps[cell.step]
        x, y, width, height, shrink = self._room((cell.section, cell.step), cell.width, cell.height)
        tint = PANEL if section.letter else PAGE
        picture, scale = self._step_picture(cell.section, cell.step, shrink)
        w, h = (v / DENSITY for v in picture.size)
        left = cell.x + x + max((width - w) / 2, 0)
        top = cell.y + y + max((height - h) / 2, 0)
        self._image(picture, left, top, tint)
        if step.lift:
            self._arrows(cell, step, picture, left, top, scale)

        inset = 10 * u if section.letter else 0.0
        entries = self._entries(section, step)
        placed, box_width, box_height = self._box_layout(entries, (cell.width - 2 * inset) * 0.92)
        self._parts_box(placed, cell.x + inset, cell.y + inset, box_width, box_height)
        number_y = cell.y + inset + box_height + 34 * u
        size = 24 if section.letter else 36
        self._text(cell.x + inset + 2 * u, number_y, str(step.number), size * u, bold=True)
        if section.letter:
            self._badge(cell, section, step)
        if self._turned(section, cell.step):
            self._turn_icon(cell.x + cell.width - inset - 20 * u, cell.y + inset + 20 * u)

    @staticmethod
    def _turned(section: Section, step: int) -> bool:
        view = section.steps[step].view
        return view != (section.steps[step - 1].view if step else HOME)

    def _step_picture(self, s: int, k: int, shrink: float) -> tuple[Picture, float]:
        section = self.plan.sections[s]
        step = section.steps[k]
        # Peu d'échelles différentes : les pièces déjà dessinées resservent.
        scale = _step_down(self.scale(s, k) * min(1.0, shrink))
        dots = scale * DENSITY * SS
        key = (s, step.view, dots)
        items = self.items(s)
        start = sum(len(before.added) for before in section.steps[:k])
        fresh = items[start : start + len(step.added)]
        canvas, done = self._canvases.get(key, (None, 0))
        if canvas is None or done > start:
            # Une toile sert à une vue d'une section : les autres ne resserviront pas.
            self._canvases = {q: c for q, c in self._canvases.items() if q[0] == s}
            if len(self._canvases) >= 3:
                self._canvases.pop(next(iter(self._canvases)))
            canvas, done = (
                Canvas.around(self.scene.renderer, step.view, dots, items, self._line(scale),
                              margin=round(24 + step.lift * dots)),
                0,
            )  # fmt: skip
        canvas.add(items[done:start])
        ring = 2.0 * SS * DENSITY * 0.6
        # Tout est nouveau à la première étape : rien à cerner.
        marked = [i.key for i in fresh] if k else []
        if step.lift:
            self._canvases[key] = canvas, start
            low, high = screen_box(self.scene.meshes, items, step.view)
            a, b = screen_box(self.scene.meshes, lifted(fresh, step, step.lift), step.view)
            wide = canvas
            if (a < low).any() or (b > high).any():
                wide = Canvas.around(self.scene.renderer, step.view, dots,
                                     [*items, *lifted(fresh, step, step.lift)],
                                     self._line(scale))  # fmt: skip
                wide.add(items[:start])
            else:
                wide = canvas.copy()
            wide.add(lifted(fresh, step, step.lift))
            return wide.picture(marked, self.accent, ring), scale
        canvas.add(fresh)
        self._canvases[key] = canvas, start + len(fresh)
        return canvas.picture(marked, self.accent, ring), scale

    def _arrows(
        self, cell: Cell, step: Step, picture: Picture, left: float, top: float, scale: float
    ) -> None:
        """Une flèche par geste, de la pièce écartée vers sa place."""
        import numpy as np

        frame = frame_of(self.plan.sections[cell.section])
        axes = step.view.axes()[:2] * np.array([[1.0], [-1.0]])
        drawn: list[np.ndarray] = []
        for group, way in step.moves():
            items = self.scene.items(group, frame)
            low, high = screen_box(self.scene.meshes, items, step.view)
            target = (low + high) / 2
            shift = axes @ offset(way, step.lift)
            length = float(np.linalg.norm(shift))
            if length < 1:
                continue
            ahead = -shift / length
            half = float(np.abs(ahead * (high - low) / 2).sum())
            reach = min(half, length * 0.5 + 6)
            start, end = target + shift + ahead * reach, target + ahead * min(half * 0.2, 8)
            if float((end - start) @ ahead) < 14 / scale:
                start = end - ahead * 14 / scale
            if any(float(np.abs(start - other).max()) * scale < 12 for other in drawn):
                continue  # deux pièces côte à côte : une flèche suffit
            drawn.append(start)
            points = [
                (
                    left + float(p[0]) * scale - picture.left / DENSITY,
                    top + float(p[1]) * scale - picture.top / DENSITY,
                )
                for p in (start, end)
            ]
            self._arrow(*points[0], *points[1])

    def _cover(self, _: Page) -> None:
        u = self.unit
        title = self.scene.model.title
        number = re.match(r"\s*(\d{3,7})-\d+\s+(.*)", title)
        name = number[2] if number else title[:1].upper() + title[1:]
        bottom = 118 * u
        self._whole(HOME, 40 * u, 30 * u, self.width - 80 * u, self.height - bottom - 44 * u,
                    "#DCE8F1")  # fmt: skip
        y = self.height - bottom
        self._rect(0, y, self.width, bottom, INK)
        size = 34 * u
        while self._text_width(name, size) > self.width - 250 * u and size > 14 * u:
            size -= u
        self._text(40 * u, y + 58 * u, name, size, bold=True, color="#FFFFFF")
        line = f"Set {number[1]}" if number else "Création Brick Factory"
        self._text(40 * u, y + 84 * u, line, 14 * u, color="#B9CAD6")
        count = len(self.scene.model.bricks)
        right = self.width - 40 * u
        self._text(right, y + 58 * u, str(count), 34 * u, bold=True, color="#FFFFFF", align="right")
        self._text(right, y + 84 * u, "pièces" if count > 1 else "pièce", 14 * u,
                   color="#B9CAD6", align="right")  # fmt: skip
        self._text(right - 90 * u, y + 58 * u, _age(count), 34 * u, bold=True, color="#FFFFFF",
                   align="right")  # fmt: skip
        self._text(right - 90 * u, y + 84 * u, "ans", 14 * u, color="#B9CAD6", align="right")

    def _final(self, _: Page) -> None:
        u = self.unit
        height = self.height - 2 * self.margin
        big = (self.width - 2 * self.margin) * 0.68
        self._whole(HOME, self.margin, self.margin, big, height - 14 * u, PAGE)
        side = self.width - 2 * self.margin - big - 16 * u
        x = self.margin + big + 16 * u
        for n, view in enumerate((View(HOME.azimuth + 180, 30), View(HOME.azimuth - 90, 30))):
            top = self.margin + n * (height / 2)
            self._rounded(x, top, side, height / 2 - 12 * u, BOX, BOX_EDGE, 8 * u)
            self._whole(view, x + 8 * u, top + 8 * u, side - 16 * u, height / 2 - 28 * u, BOX)

    def _whole(
        self, view: View, x: float, y: float, width: float, height: float, tint: str
    ) -> None:
        """Le modèle entier, le plus grand possible dans ce cadre."""
        import numpy as np

        items = self.scene.items(range(len(self.scene.model.bricks)), np.eye(4))
        low, high = screen_box(self.scene.meshes, items, view)
        size = high - low + 2
        scale = min(width / float(size[0]), height / float(size[1]), 1.6 * REAL_SIZE)
        canvas = Canvas.around(
            self.scene.renderer, view, scale * DENSITY * SS, items, line=self._line(scale)
        )
        canvas.add(items)
        picture = canvas.picture()
        w, h = (v / DENSITY for v in picture.size)
        self._image(picture, x + (width - w) / 2, y + (height - h) / 2, tint)

    def _lot(self, page: Page) -> None:
        u = self.unit
        x, y = self.margin + 38 * u, self.margin + 42 * u
        self._disc(x, y, 38 * u, INK)
        self._text(x, y + 17 * u, str(page.lot), 48 * u, bold=True, color="#FFFFFF", align="center")
        x += 54 * u
        self._text(x, y + 1 * u, f"Sachet {page.lot}", 24 * u, bold=True)
        count = f"{page.pieces} pièce" + ("s" if page.pieces > 1 else "")
        self._text(x, y + 22 * u, f"{count} à réunir avant de monter", 13 * u, color=SOFT)
        self._sheet(page, self._lot_top)

    def _parts_page(self, page: Page) -> None:
        self._sheet(page, self.margin, reference=True)

    # --- Inventaire ---------------------------------------------------------------------

    def _table(self, count: int, top: float) -> tuple[int, int, float, float]:
        """Colonnes, lignes et taille des cases : serrer un peu évite une page presque vide."""
        wide = self.width - 2 * self.margin
        tall = self.height - self.margin - top - 16 * self.unit
        best = (0, 0)
        for columns, rows in ((7, 4), (8, 5), (9, 5)):
            if not best[0] or -(-count // (columns * rows)) < -(-count // (best[0] * best[1])):
                best = (columns, rows)
        return *best, wide / best[0], min(tall / best[1], 104 * self.unit)

    def _sheets(self, lines: list[PartLine], top: float) -> list[list[PartLine]]:
        """Répartit l'inventaire sur des pages de cases égales."""
        columns, rows, _, _ = self._table(len(lines), top)
        per_page = columns * rows
        return [lines[i : i + per_page] for i in range(0, len(lines), per_page)]

    def _sheet(self, page: Page, top: float, reference: bool = False) -> None:
        u = self.unit
        columns, _, width, height = self._table(page.total, top)
        for n, line in enumerate(page.lines):
            left = self.margin + n % columns * width
            bottom = top + (n // columns + 1) * height
            picture = self._fitted(line, width - 18 * u, height - 34 * u)
            w, h = (v / DENSITY for v in picture.size)
            self._image(picture, left + (width - 12 * u - w) / 2, bottom - 28 * u - h, PAGE)
            self._text(left + 4 * u, bottom - 14 * u, f"{line.count}×", 12 * u, bold=True)
            if reference:
                self._text(left + width - 14 * u, bottom - 14 * u, line.ldraw_id[:12], 8 * u,
                           color=SOFT, align="right")  # fmt: skip

    def _fitted(self, line: PartLine, width: float, height: float) -> Picture:
        item = _lone(line)
        low, high = screen_box(self.scene.meshes, [item], HOME)
        size = high - low + 2
        scale = min(0.62 * REAL_SIZE * self.unit, width / float(size[0]), height / float(size[1]))
        key = ("fit", line.ldraw_id, line.color, round(scale, 4))
        if key not in self._parts:
            canvas = Canvas.around(
                self.scene.renderer, HOME, scale * DENSITY * SS, [item], line=self._line(scale)
            )
            canvas.add([item])
            self._parts[key] = canvas.picture()
        return self._parts[key]

    # --- Éléments ------------------------------------------------------------------------

    def _parts_box(
        self,
        placed: Sequence[tuple[Any, int, Picture, bool, float, float]],
        x: float,
        y: float,
        width: float,
        height: float,
    ) -> None:
        u = self.unit
        self._rounded(x, y, width, height, BOX, BOX_EDGE, 6 * u)
        for entry, count, picture, real, left, top in placed:
            self._image(picture, x + left, y + top, BOX)
            foot = y + top + picture.size[1] / DENSITY + 11.5 * u
            self._text(x + left, foot, f"{count}×", 11.5 * u, bold=True)
            if not isinstance(entry, PartLine):
                letter = self.plan.sections[entry].letter
                self._tag(x + left + 26 * u, foot - 4 * u, letter)
                continue
            length = _axle_length(self._title(entry)) or _beam_length(self._title(entry))
            if length:
                spot = x + left + 30 * u
                self._disc(spot, foot - 4 * u, 6.5 * u, BOX, INK)
                self._text(spot, foot - 1 * u, length, 8 * u, bold=True, align="center")
                if real:
                    self._text(spot + 11 * u, foot - 1 * u, "1:1", 8 * u, color=SOFT)

    def _badge(self, cell: Cell, section: Section, step: Step) -> None:
        """Repère du sous-ensemble, et nombre d'exemplaires à la dernière étape."""
        u = self.unit
        x, y = cell.x + cell.width - 22 * u, cell.y + cell.height - 20 * u
        self._tag(x, y, section.letter, 11 * u)
        if section.count > 1 and step is section.steps[-1]:
            self._text(x - 18 * u, y + 8 * u, f"{section.count}×", 24 * u, bold=True, align="right")

    def _tag(self, x: float, y: float, letter: str, size: float = 0.0) -> None:
        size = size or 7 * self.unit
        wide = max(size * 2, self._text_width(letter, size * 1.3) + size)
        self._rounded(x - wide / 2, y - size, wide, 2 * size, PANEL_EDGE, PANEL_EDGE, size * 0.6)
        self._text(x, y + size * 0.47, letter, size * 1.3, bold=True, align="center")

    def _footer(self, number: int, share: float) -> None:
        u = self.unit
        y = self.height - 15 * u
        self._text(self.width - self.margin, y + 3 * u, str(number), 10 * u, color=SOFT,
                   align="right")  # fmt: skip
        left, right = self.margin, self.width - self.margin - 30 * u
        self._line_at(left, y, right, y, "#CBD8E2", 3 * u)
        if share > 0:
            self._line_at(left, y, left + (right - left) * share, y, self._accent_hex(), 3 * u)

    def _accent_hex(self) -> str:
        return "#{:02X}{:02X}{:02X}".format(*self.accent)

    def _turn_icon(self, x: float, y: float) -> None:
        """Deux flèches en cercle : on tourne le modèle."""
        u = self.unit
        radius = 10 * u
        self._disc(x, y, 17 * u, BOX, BOX_EDGE)
        pdf = self.pdf
        pdf.setLineCap(0)
        pdf.setLineWidth(2.6 * u)
        pdf.setStrokeColor(INK)
        pdf.setFillColor(INK)
        cy = self.height - y
        for start in (20, 200):
            pdf.arc(x - radius, cy - radius, x + radius, cy + radius, start, 125)
            angle = math.radians(start + 125)
            px, py = x + radius * math.cos(angle), cy + radius * math.sin(angle)
            tx, ty = -math.sin(angle), math.cos(angle)
            nx, ny = math.cos(angle), math.sin(angle)
            head = pdf.beginPath()
            head.moveTo(px + tx * 7 * u, py + ty * 7 * u)
            head.lineTo(px + nx * 4.6 * u, py + ny * 4.6 * u)
            head.lineTo(px - nx * 4.6 * u, py - ny * 4.6 * u)
            head.close()
            pdf.drawPath(head, stroke=0, fill=1)

    def _arrow(self, x0: float, y0: float, x1: float, y1: float) -> None:
        u = self.unit
        length = math.hypot(x1 - x0, y1 - y0)
        dx, dy = (x1 - x0) / length, (y1 - y0) / length
        head = min(11 * u, length * 0.6)
        bx, by = x1 - dx * head, y1 - dy * head
        pdf = self.pdf
        for color, extra in (("#FFFFFF", 2.6 * u), (self._accent_hex(), 0.0)):
            self._line_at(x0, y0, bx, by, color, 3.4 * u + extra)
            path = pdf.beginPath()
            path.moveTo(x1, self.height - y1)
            path.lineTo(bx - dy * head * 0.55, self.height - (by + dx * head * 0.55))
            path.lineTo(bx + dy * head * 0.55, self.height - (by - dx * head * 0.55))
            path.close()
            pdf.setFillColor(color)
            pdf.setStrokeColor(color)
            pdf.setLineJoin(1)
            pdf.setLineWidth(max(extra, 0.1))
            pdf.drawPath(path, stroke=1, fill=1)

    # --- Primitives : y est compté depuis le haut de la page --------------------------------

    def _background(self, color: str) -> None:
        self._rect(0, 0, self.width, self.height, color)

    def _rect(self, x: float, y: float, width: float, height: float, color: str) -> None:
        self.pdf.setFillColor(color)
        self.pdf.rect(x, self.height - y - height, width, height, stroke=0, fill=1)

    def _rounded(
        self, x: float, y: float, width: float, height: float, fill: str, edge: str, radius: float
    ) -> None:
        self.pdf.setFillColor(fill)
        self.pdf.setStrokeColor(edge)
        self.pdf.setLineWidth(1.0 * self.unit)
        self.pdf.roundRect(x, self.height - y - height, width, height, radius, stroke=1, fill=1)

    def _disc(self, x: float, y: float, radius: float, fill: str, edge: str = "") -> None:
        self.pdf.setFillColor(fill)
        self.pdf.setStrokeColor(edge or fill)
        self.pdf.setLineWidth(1.0 * self.unit)
        self.pdf.circle(x, self.height - y, radius, stroke=1, fill=1)

    def _line_at(
        self, x0: float, y0: float, x1: float, y1: float, color: str, width: float
    ) -> None:
        self.pdf.setLineCap(1)
        self.pdf.setStrokeColor(color)
        self.pdf.setLineWidth(width)
        self.pdf.line(x0, self.height - y0, x1, self.height - y1)

    def _text(
        self,
        x: float,
        y: float,
        text: str,
        size: float,
        *,
        bold: bool = False,
        color: str = INK,
        align: str = "left",
    ) -> None:
        self.pdf.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        self.pdf.setFillColor(color)
        draw = {
            "left": self.pdf.drawString,
            "right": self.pdf.drawRightString,
            "center": self.pdf.drawCentredString,
        }[align]
        draw(x, self.height - y, text)

    @staticmethod
    def _text_width(text: str, size: float) -> float:
        from reportlab.pdfbase.pdfmetrics import stringWidth

        return float(stringWidth(text, "Helvetica-Bold", size))

    def _image(self, picture: Picture, x: float, y: float, tint: str) -> None:
        """Pose une image, fondue dans la couleur qui se trouve derrière elle."""
        import numpy as np
        from PIL import Image
        from reportlab.lib.utils import ImageReader

        alpha = picture.alpha[..., None].astype(np.float32) / 255
        ground = np.array([int(tint[i : i + 2], 16) for i in (1, 3, 5)], dtype=np.float32)
        mixed = (picture.rgb * alpha + ground * (1 - alpha) + 0.5).astype(np.uint8)
        buffer = io.BytesIO()
        Image.fromarray(mixed).save(buffer, "JPEG", quality=88, subsampling=0)
        buffer.seek(0)
        width, height = (v / DENSITY for v in picture.size)
        self.pdf.drawImage(ImageReader(buffer), x, self.height - y - height, width, height)


def _step_down(scale: float) -> float:
    """Échelle la plus proche en dessous, dans une gamme de six par doublement."""
    return float(REAL_SIZE * 2 ** (math.floor(6 * math.log2(scale / REAL_SIZE) + 0.02) / 6))


def _lone(line: PartLine) -> Item:
    """La pièce seule, dans sa position LDraw."""
    import numpy as np

    return Item(0, line.ldraw_id, line.color, np.eye(4))


def _axle_length(title: str) -> str:
    match = re.match(r"Technic Axle\s+(\d+)(?:\s|$)", title)
    return match[1] if match else ""


def _beam_length(title: str) -> str:
    match = re.match(r"Technic Beam\s+(\d+)(?:\s|$)", title)
    return match[1] if match else ""


def _age(pieces: int) -> str:
    """Âge indicatif, d'après la taille."""
    return next((age for limit, age in ((60, "5+"), (200, "7+"), (600, "9+"), (1500, "12+"))
                 if pieces < limit), "16+")  # fmt: skip


def _accent(scene: Scene) -> Rgb:
    """Couleur de contour la plus visible sur les teintes de ce modèle."""
    from brick_factory.instructions.render import rgb_of

    colors = Counter(b.color_code for b in scene.model.bricks)
    total = sum(colors.values())

    def contrast(value: str) -> float:
        mine = rgb_of(value)
        return sum(
            count / total * min(math.dist(mine, rgb_of(scene.renderer.color(code).value)), 160)
            for code, count in colors.items()
        )

    best = max(_ACCENTS, key=contrast)
    # L'orange reste le choix habituel si rien n'est nettement meilleur.
    return rgb_of(_ACCENTS[0] if contrast(_ACCENTS[0]) > 0.85 * contrast(best) else best)
