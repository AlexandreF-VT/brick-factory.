"""Mode « avec mes pièces » : construire seulement avec ce qui est déjà imprimé.

Le stock compte les pièces sorties de l'imprimante. Celles des modèles qu'Alexandre a
indiqués « montés » sont mises de côté, sauf s'il accepte de les démonter.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from brick_factory.engine.form import MIN_SIZE
from brick_factory.engine.generate import (
    Generated,
    Options,
    draw,
    generated,
    hollowed,
    save,
    solve,
    source_meshes,
)
from brick_factory.engine.stock import Stock, usable
from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.parts.colors import palette

if TYPE_CHECKING:
    import trimesh

    from brick_factory.project.store import Store, Version
    from brick_factory.sources.ldraw_geometry import LDrawLibrary

#: Part des cellules qui peuvent rester vides sans abîmer la forme.
_MAX_GAPS = 0.03
#: Tentative suivante si le stock ne suffit pas.
_SHRINK = 0.88

Progress = Callable[[int, int, str], None]


@dataclass
class Inventory:
    """Pièces libres, par (numéro LDraw, code de couleur)."""

    free: dict[tuple[str, int], int]
    set_aside: dict[str, int] = field(default_factory=dict)
    """Pièces retenues par des modèles montés, par nom de projet."""

    @property
    def usable(self) -> dict[tuple[str, int], int]:
        """Celles que le moteur sait poser."""
        known = usable()
        return {key: n for key, n in self.free.items() if key[0] in known and n > 0}


def inventory(store: Store, take_apart: bool = False, but: str | None = None) -> Inventory:
    """Stock, moins les pièces des modèles montés (``take_apart`` : les compter aussi).

    ``but`` : projet que l'on refait, dont les pièces restent libres.
    """
    from brick_factory.guide.library import built_projects
    from brick_factory.project.prints import stock_of

    free = Counter({key: n for key, n in stock_of(store).items() if n > 0})
    aside: dict[str, int] = {}
    if not take_apart:
        live = {p.id: p for p in store.projects()}
        for project in built_projects(store):
            if project == but or project not in live or not live[project].latest:
                continue
            model = store.load_model(store.version(project))
            used = Counter((b.ldraw_id, b.color_code) for b in model.bricks)
            held = sum(min(n, free[key]) for key, n in used.items())
            free -= used  # ne descend pas sous zéro
            if held:
                aside[live[project].name] = held
    return Inventory(dict(free), aside)


@dataclass
class Reused:
    generated: Generated
    options: Options
    asked: int
    """Taille voulue, en tenons ; ``options.size`` est celle qui tient dans le stock."""


def build(
    meshes: list[trimesh.Trimesh],
    options: Options,
    pieces: Mapping[tuple[str, int], int],
    progress: Progress | None = None,
) -> Reused:
    """La plus grande version de la forme, jusqu'à la taille voulue, faisable avec ce stock."""
    known = palette()
    codes = sorted({code for _, code in pieces if code in known})
    colors = [known[code] for code in codes]
    everything = Stock.count(pieces, colors)
    if not everything.cells():
        raise NotFoundError(
            "aucune pièce utilisable en stock : imprimer un plateau, ou compter ses pièces "
            "(dire à Claude ce que tu as)"
        )
    if options.color is None and options.colors is None and not options.recolor:
        options = options.model_copy(update={"colors": [str(code) for code in codes]})
    asked = size = options.size
    while size >= MIN_SIZE:
        if progress:
            progress(0, 1, f"essai à {size} tenons")
        attempt = options.model_copy(update={"size": size, "tries": 3})
        form = draw(meshes, attempt)
        solid = form.full.copy()
        form.full = hollowed(form.full) if options.hollow else form.full
        # Les couleurs de la forme d'abord, puis tout ce qu'il y a d'autre en stock.
        form.colors += [c for c in colors if c not in form.colors]
        stock = Stock.count(pieces, form.colors)
        # Le stock doit d'abord contenir assez de matière.
        if stock.cells() >= form.full.sum() * (1 - _MAX_GAPS):
            load, layout, notes = solve(form, solid, attempt, stock=stock)
            gaps = float(layout.gaps().sum()) / float(form.full.sum())
            if layout.pieces and gaps <= _MAX_GAPS and load <= 1 and not layout.floating():
                made = generated(form, solid, layout, notes)
                if size < asked:
                    made.warnings.append(
                        f"{size} tenons au lieu de {asked} : ton stock ne va pas plus loin"
                    )
                return Reused(made, attempt, asked)
        size = min(size - 1, round(size * _SHRINK))
    raise BrickFactoryError(
        f"ton stock ({sum(pieces.values())} pièces libres) ne suffit pas pour cette forme, même "
        "en petit : imprimer d'autres pièces ou choisir une forme plus simple"
    )


def rebuild(
    store: Store,
    project: str,
    version: int | None = None,
    *,
    size: int | None = None,
    take_apart: bool = False,
    library: LDrawLibrary | None = None,
    progress: Progress | None = None,
) -> tuple[Version, Reused]:
    """Refait un modèle avec les seules pièces en stock, comme nouvelle version."""
    from brick_factory.engine.variants import origin

    start = store.version(project, version)
    base = origin(store, start)
    options = base.options.model_copy(update={"size": size} if size else {})
    options = Options.model_validate(options.model_dump())
    meshes, options = source_meshes(store, base.source, options)
    found = inventory(store, take_apart, but=start.project_id)
    made = build(meshes, options, found.usable, progress)
    count = len(made.generated.bricks)
    note = f"Avec mes pièces : {count} pièces du stock ({made.options.size} tenons)"
    saved = save(
        store, start.project_id, made.generated, made.options, base.source, note, library,
        more={"stock": {"asked": made.asked, "take_apart": take_apart}},
    )  # fmt: skip
    return saved, made


def missing(store: Store, version: Version, take_apart: bool = False) -> dict[str, Any]:
    """Ce qu'un modèle, tel quel, demande de plus que le stock."""
    free = inventory(store, take_apart, but=version.project_id)
    model = store.load_model(version)
    needed = Counter((b.ldraw_id, b.color_code) for b in model.bricks)
    lacking = {key: n - free.free.get(key, 0) for key, n in needed.items()}
    total = sum(n for n in lacking.values() if n > 0)
    return {
        "pieces": len(model.bricks),
        "in_stock": len(model.bricks) - total,
        "missing": total,
        "free_pieces": sum(free.free.values()),
        "usable_pieces": sum(free.usable.values()),
        "set_aside": free.set_aside,
    }


def from_stock(store: Store, version: Version) -> dict[str, Any] | None:
    """Conditions d'une version faite avec les pièces en stock, sinon ``None``."""
    from brick_factory.engine.variants import details

    found: dict[str, Any] | None = details(store, version).get("stock")
    return found


def available(store: Store, version: Version) -> dict[tuple[str, int], int]:
    """Pièces du stock que les plateaux de cette version peuvent employer."""
    asked = from_stock(store, version) or {}
    return inventory(store, bool(asked.get("take_apart")), but=version.project_id).free
