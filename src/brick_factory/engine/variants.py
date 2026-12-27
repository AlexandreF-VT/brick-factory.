"""Trois versions d'une même idée : compacte, détaillée, économe en pièces.

Elles sont refaites depuis la forme d'origine, notée dans ``generation.json``, et rangées
comme trois versions du projet. Garder l'une d'elles la recopie en dernière version : rien
n'est effacé, et la notice comme les plateaux partent de la dernière.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from brick_factory.engine.form import MAX_SIZE, MIN_SIZE
from brick_factory.engine.generate import GENERATION_FILE, Options, generate, save, source_meshes
from brick_factory.errors import BrickFactoryError
from brick_factory.fabrication.planning import SPARE_RATE
from brick_factory.project.model import BrickModel

if TYPE_CHECKING:
    from brick_factory.project.store import Store, Version
    from brick_factory.sources.ldraw_geometry import LDrawLibrary

Kind = Literal["compacte", "détaillée", "économe"]
KINDS: tuple[Kind, ...] = ("compacte", "détaillée", "économe")
ABOUT: dict[str, str] = {
    "compacte": "plus petite, pour aller vite",
    "détaillée": "plus grande, au plus près de la forme",
    "économe": "même taille, le moins de pièces possible",
}

Progress = Callable[[int, int, str], None]


@dataclass(frozen=True)
class Origin:
    """D'où vient un modèle : sa forme, ses réglages, et la version qui les porte."""

    source: dict[str, Any]
    options: Options
    version: int


def details(store: Store, version: Version) -> dict[str, Any]:
    """Contenu de ``generation.json``, vide si le modèle ne vient pas d'une forme."""
    text = store.load_files(version, [GENERATION_FILE]).get(GENERATION_FILE)
    found: dict[str, Any] = json.loads(text) if text else {}
    return found


def origin(store: Store, version: Version) -> Origin:
    """Forme d'origine de cette version, ou de la plus récente avant elle.

    Une variante renvoie aux réglages de son modèle de départ : demander trois versions d'une
    version compacte ne la réduit pas encore.
    """
    known = {v.number: v for v in store.versions(version.project_id)}
    for number in range(version.number, 0, -1):
        if number not in known:
            continue
        found = details(store, known[number])
        base = found.get("variant", {}).get("of")
        repainted = found.get("options", {}).get("recolor", {})
        if base in known and (first := details(store, known[base])):
            found, number = first, base
            found["options"]["recolor"] = repainted
        if "source" in found:
            return Origin(found["source"], Options.model_validate(found["options"]), number)
    raise BrickFactoryError(
        "ce modèle ne vient pas d'une forme 3D (set importé, ou briques posées une à une) : "
        "impossible de le refaire autrement"
    )


def adapt(kind: Kind, options: Options) -> Options:
    """Réglages d'une variante, depuis ceux du modèle de départ."""
    if kind == "compacte":
        return options.model_copy(update={"size": max(MIN_SIZE, round(options.size * 0.66))})
    if kind == "détaillée":
        return options.model_copy(
            update={
                "size": min(MAX_SIZE, max(options.size + 2, round(options.size * 1.4))),
                "max_colors": min(15, options.max_colors + 3),
                "slopes": True,
            }
        )
    return options.model_copy(
        update={
            "slopes": False,
            "finish": "studs",
            "max_colors": min(3, options.max_colors),
            "saving": True,
            "tries": 8,
        }
    )


def propose(
    store: Store,
    project: str,
    version: int | None = None,
    kinds: Sequence[Kind] = KINDS,
    library: LDrawLibrary | None = None,
    progress: Progress | None = None,
) -> list[Version]:
    """Fabrique les variantes demandées et les range comme nouvelles versions."""
    start = store.version(project, version)
    base = origin(store, start)
    made = []
    for done, kind in enumerate(kinds):
        if progress:
            progress(done, len(kinds), f"version {kind}")
        options = adapt(kind, base.options)
        meshes, options = source_meshes(store, base.source, options)
        result = generate(meshes, options)
        note = f"Version {kind} : {ABOUT[kind]} ({options.size} tenons)"
        more = {"variant": {"kind": kind, "of": base.version}}
        made.append(
            save(store, start.project_id, result, options, base.source, note, library, more=more)
        )
    return made


def listing(store: Store, project: str) -> list[dict[str, Any]]:
    """Dernier jeu de variantes du projet, avec le modèle de départ, pour comparer."""
    found = store.project(project)
    versions = {v.number: v for v in store.versions(found.id)}
    latest: dict[str, int] = {}
    base = None
    for number in sorted(versions, reverse=True):
        about = details(store, versions[number]).get("variant")
        if about is None or about.get("copy_of") or about["of"] not in versions:
            continue
        if base is None:
            base = about["of"]
        if about["of"] == base:
            latest.setdefault(about["kind"], number)
    if base is None:
        return []
    rows = [("départ", "le modèle de départ", base)]
    rows += [(kind, ABOUT[kind], latest[kind]) for kind in KINDS if kind in latest]
    return [_facts(store, versions[number], kind, about) for kind, about, number in rows]


def _facts(store: Store, version: Version, kind: str, about: str) -> dict[str, Any]:
    model, made = store.load_model(version), details(store, version)
    return {
        "kind": kind,
        "about": about,
        "version": version.number,
        "bricks": len(model.bricks),
        "part_types": len({b.ldraw_id for b in model.bricks}),
        "colors": len({b.color_code for b in model.bricks}),
        "grams": weight(model),
        "size_mm": size_mm(model),
        "fidelity": made.get("fidelity"),
    }


def size_mm(model: BrickModel) -> tuple[int, int, int]:
    """Largeur, profondeur et hauteur, sans les tenons du dessus."""
    from brick_factory.parts.catalog import by_id

    known = {spec.ldraw_id: spec.plates for spec in by_id().values()}
    low = [min(getattr(b, axis) for b in model.bricks) for axis in "xyz"]
    high = [
        max(b.x + b.size[0] for b in model.bricks),
        max(b.y + b.size[1] for b in model.bricks),
        max(b.z + known.get(b.ldraw_id, 3) for b in model.bricks),
    ]
    x, y, z = (round((b - a) * unit) for a, b, unit in zip(low, high, (8.0, 8.0, 3.2), strict=True))
    return x, y, z


def weight(model: BrickModel) -> int | None:
    """Grammes d'ABS, rechanges comprises. ``None`` : une pièce n'est pas au catalogue."""
    from brick_factory.checks.shapes import part_mass

    total = 0.0
    for brick in model.bricks:
        mass = part_mass(brick.ldraw_id)
        if mass is None:
            return None
        total += mass
    return round(total * (1 + SPARE_RATE))


def keep(store: Store, project: str, number: int) -> Version:
    """Fait de cette version la dernière du projet. Les autres restent."""
    chosen = store.version(project, number)
    if chosen.number == store.project(chosen.project_id).latest:
        return chosen
    files: dict[str, str | bytes] = dict(store.attachments(chosen))
    if about := details(store, chosen):
        if "variant" in about:
            about["variant"]["copy_of"] = chosen.number
        files[GENERATION_FILE] = json.dumps(about, ensure_ascii=False, indent=1)
    note = f"Version {chosen.number} choisie. {chosen.note}".strip()
    model = store.load_model(chosen)
    return store.add_version(chosen.project_id, model, store.load_ldraw(chosen), note, files)
