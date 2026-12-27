"""Contrôle complet d'un modèle, en un bilan court : ``model_check`` et la visionneuse."""

from __future__ import annotations

import importlib.util
from dataclasses import replace
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, Field

from brick_factory.checks.assembly import Assembly, assemble
from brick_factory.checks.stability import stability
from brick_factory.errors import BrickFactoryError
from brick_factory.project.model import BrickModel
from brick_factory.sources.ldraw_geometry import LDrawLibrary

if TYPE_CHECKING:
    from brick_factory.project.store import Store, Version

#: Au-delà de cette part de la retenue d'un tenon, la liaison est dite chargée.
FRAGILE_LOAD = 0.5

Level = Literal["error", "warning", "info"]


class Problem(BaseModel):
    """Un défaut, et les pièces concernées."""

    kind: Literal[
        "collision", "floating", "overloaded", "tipping", "fragile", "weak", "separate",
        "doubtful", "unmeasured", "oversize", "stability_unknown",
    ]  # fmt: skip
    level: Level
    text: str
    pieces: list[int] = Field(default_factory=list)
    """Numéros des pièces, à partir de 1, dans l'ordre du modèle."""


class ModelCheck(BaseModel):
    status: Literal["ok", "warning", "error", "loose"]
    """``loose`` : planche de pièces non assemblée, rien à contrôler."""
    pieces: int
    links: int = 0
    """Paires de pièces emboîtées."""
    studs: int = 0
    """Tenons pris."""
    load: float | None = None
    """Effort du tenon le plus chargé (1 = il lâche), ou ``None`` si non calculé."""
    problems: list[Problem] = Field(default_factory=list)

    def summary(self, limit: int = 8) -> dict[str, Any]:
        """Version courte pour Claude."""
        result: dict[str, Any] = {
            "status": self.status,
            "pieces": self.pieces,
            "links": self.links,
            "studs_engaged": self.studs,
            "max_stud_load": None if self.load is None else round(self.load, 2),
            "problems": [
                {
                    "kind": p.kind,
                    "level": p.level,
                    "text": p.text,
                    "pieces": p.pieces[:12],
                    **({"pieces_total": len(p.pieces)} if len(p.pieces) > 12 else {}),
                }
                for p in self.problems[:limit]
            ],
        }
        if len(self.problems) > limit:
            result["more_problems"] = len(self.problems) - limit
        return result


def loose_parts(model: BrickModel) -> ModelCheck:
    """Bilan d'une planche de pièces : posée à plat, elle n'est pas un assemblage."""
    return ModelCheck(status="loose", pieces=len(model.bricks))


def check_model(
    model: BrickModel, library: LDrawLibrary | None = None, resting: frozenset[int] = frozenset()
) -> ModelCheck:
    """Collisions, pièces flottantes, liaisons faibles, stabilité et taille des pièces.

    ``resting`` : rangs des pièces d'un couvercle fermé. Posé sur les parois, il ne pèse pas
    sur ses charnières.
    """
    assembly = assemble(model, library)
    # Une pièce mesurée dans LDraw a une forme simplifiée : le défaut est alors « à vérifier ».
    exact = all(p.shape.computed for p in assembly.pieces.values())
    serious: Level = "error" if exact else "warning"
    problems = [
        *_collisions(assembly, model),
        *_groups(assembly, model),
    ]
    forces = stability(_without_lid(assembly, resting) if resting else assembly)
    if forces.status == "overloaded":
        worst = forces.strained[0]
        problems.append(
            Problem(
                kind="overloaded",
                level=serious,
                text=("" if exact else "d'après le calcul, ")
                + f"se déboîte sous son poids : une liaison porte {worst[2]:.1f} fois "
                "ce qu'un tenon retient",
                pieces=_numbers({i for a, b, load in forces.strained if load > 1 for i in (a, b)}),
            )
        )
    elif forces.status == "tipping":
        problems.append(
            Problem(kind="tipping", level=serious, text="bascule : son poids sort de sa base")
        )
    elif forces.status == "unknown":
        problems.append(
            Problem(
                kind="stability_unknown",
                level="warning",
                text="stabilité non calculée (modèle trop grand ou trop complexe)",
            )
        )
    elif forces.load > FRAGILE_LOAD:
        problems.append(
            Problem(
                kind="fragile",
                level="warning",
                text=f"tient, mais une liaison est chargée à {forces.load:.0%} de sa limite",
                pieces=_numbers({i for a, b, _ in forces.strained for i in (a, b)}),
            )
        )
    problems += _weak(assembly, model)
    problems += _oversize(assembly, model)
    if assembly.doubtful:
        problems.append(
            Problem(
                kind="doubtful",
                level="info",
                text=f"{len(assembly.doubtful)} recouvrement(s) léger(s) : pièce serrée sur une "
                "autre (pneu, clip…) ou dessin LDraw simplifié",
                pieces=_numbers({i for pair in assembly.doubtful for i in pair}),
            )
        )
    if assembly.unmeasured:
        problems.append(
            Problem(
                kind="unmeasured",
                level="warning",
                text=f"{len(assembly.unmeasured)} pièce(s) non contrôlée(s) : souple(s), ou sans "
                "géométrie LDraw",
                pieces=_numbers(assembly.unmeasured),
            )
        )
    order = {"error": 0, "warning": 1, "info": 2}
    problems.sort(key=lambda p: order[p.level])
    levels = {p.level for p in problems}
    return ModelCheck(
        status="error" if "error" in levels else "warning" if "warning" in levels else "ok",
        pieces=len(model.bricks),
        links=len({frozenset((link.a, link.b)) for link in assembly.links}),
        studs=sum(link.studs for link in assembly.links),
        load=None if forces.status == "unknown" else round(forces.load, 3),
        problems=problems,
    )


def _without_lid(assembly: Assembly, resting: frozenset[int]) -> Assembly:
    """Couvercle et base jugés chacun de leur côté, le couvercle posé à plat."""
    links = [k for k in assembly.links if (k.a in resting) == (k.b in resting)]
    # Les pièces du moteur seulement : les charnières, elles, descendent plus bas.
    lows = {
        i: float(assembly.pieces[i].lower[2])
        for i in resting
        if i in assembly.pieces and assembly.pieces[i].shape.computed
    }
    under = {i for i, low in lows.items() if low <= min(lows.values()) + 1}
    return replace(assembly, links=links, ground=assembly.ground | under)


def check_version(
    store: Store, version: Version, library: LDrawLibrary | None = None
) -> ModelCheck:
    """Contrôle d'une version enregistrée. Une version ne change pas : le bilan est gardé."""
    from brick_factory import shapes
    from brick_factory.engine import motion
    from brick_factory.sources.set_import import load_check

    if importlib.util.find_spec("scipy") is None:
        raise BrickFactoryError(
            "contrôle impossible : bibliothèques manquantes (uv sync --all-extras)"
        )
    shapes.require_bricks(store, version)
    key = (store.current_digest(version), None if library is None else str(library.root))
    if key not in _KEPT:
        model = store.load_model(version)
        inventory = load_check(store, version)
        coupons = store.load_files(version, ["calibration.json"])  # éprouvettes posées à plat
        loose = bool(coupons) or (inventory is not None and inventory.layout == "parts")
        if len(_KEPT) >= 32:
            _KEPT.pop(next(iter(_KEPT)))
        moving = motion.load(store, version)
        lid = frozenset(moving.resting()) if moving else frozenset()
        _KEPT[key] = loose_parts(model) if loose else check_model(model, library, lid)
    return _KEPT[key]


_KEPT: dict[tuple[str, str | None], ModelCheck] = {}


def _numbers(indices: Any) -> list[int]:
    return sorted(i + 1 for i in indices)


def _name(model: BrickModel, index: int) -> str:
    brick = model.bricks[index]
    return f"n° {index + 1} {brick.name} {brick.color_name}"


def _collisions(assembly: Assembly, model: BrickModel) -> list[Problem]:
    return [
        Problem(
            kind="collision",
            level="error" if _simple(assembly, [a, b]) else "warning",
            text=f"se chevauchent : {_name(model, a)} et {_name(model, b)}",
            pieces=[a + 1, b + 1],
        )
        for a, b in assembly.collisions
    ]


def _groups(assembly: Assembly, model: BrickModel) -> list[Problem]:
    """Ce qui n'est pas relié au reste : flottant, ou simplement posé à côté."""
    problems = []
    separate: list[list[int]] = []
    unsure = bool(assembly.unmeasured)  # une pièce non mesurée fait peut-être la liaison
    for group in assembly.groups()[1:] if assembly.pieces else []:
        if assembly.rests(group):
            separate.append(group)
            continue
        label = _name(model, group[0]) if len(group) == 1 else f"{len(group)} pièces"
        problems.append(
            Problem(
                kind="floating",
                level="warning" if unsure or not _simple(assembly, group) else "error",
                text=f"flotte, relié à rien : {label}",
                pieces=_numbers(group),
            )
        )
    if separate:
        problems.append(
            Problem(
                kind="separate",
                level="info",
                text=f"{len(separate)} ensemble(s) posé(s) à part, non emboîté(s) au reste",
                pieces=_numbers(i for group in separate for i in group),
            )
        )
    return problems


def _simple(assembly: Assembly, group: list[int]) -> bool:
    """Que des pièces de forme exacte : l'absence de liaison est certaine."""
    return all(assembly.pieces[i].shape.computed for i in group)


def _weak(assembly: Assembly, model: BrickModel) -> list[Problem]:
    """Pièces de plusieurs tenons retenues par un seul : elles tournent ou se détachent."""
    held = dict.fromkeys(assembly.pieces, 0)
    firm = set()
    for link in assembly.links:
        for i in (link.a, link.b):
            held[i] += link.studs
            if not link.points:
                firm.add(i)
    weak = [
        i
        for i, count in held.items()
        if count == 1
        and i not in firm
        and i not in assembly.ground
        and model.bricks[i].size[0] * model.bricks[i].size[1] >= 2
    ]
    if not weak:
        return []
    return [
        Problem(
            kind="weak",
            level="warning",
            text=f"{len(weak)} pièce(s) tenue(s) par un seul tenon",
            pieces=_numbers(weak),
        )
    ]


def _oversize(assembly: Assembly, model: BrickModel) -> list[Problem]:
    """Pièces plus grandes que le plateau de l'imprimante."""
    from brick_factory.fabrication.profiles import load_printer
    from brick_factory.parts.nominal import LDU_MM

    volume = load_printer("bambu_x2d").build_volume_mm
    room = sorted((volume.x, volume.y, volume.z))
    large = [
        i
        for i, piece in assembly.pieces.items()
        if any(
            float(side) * LDU_MM > limit
            for side, limit in zip(sorted(piece.shape.upper - piece.shape.lower), room, strict=True)
        )
    ]
    if not large:
        return []
    names = sorted({model.bricks[i].name for i in large})
    return [
        Problem(
            kind="oversize",
            level="warning",
            text=f"trop grande(s) pour l'imprimante : {', '.join(names)}",
            pieces=_numbers(large),
        )
    ]
