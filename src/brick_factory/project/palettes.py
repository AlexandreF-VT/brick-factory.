"""Changer les couleurs d'un modèle sans le recalculer : mêmes pièces, mêmes places.

Une palette toute faite remplace chaque couleur du modèle en gardant l'ordre du plus foncé au
plus clair : le contraste reste, seule l'ambiance change.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.parts.colors import Color, resolve_color
from brick_factory.project.model import BrickModel, PlacedBrick

if TYPE_CHECKING:
    from brick_factory.project.store import Store, Version
    from brick_factory.sources.ldraw_geometry import LDrawLibrary

#: Couleurs de la table intégrée, toutes courantes en ABS ou proches d'un ABS courant.
PALETTES: dict[str, tuple[str, ...]] = {
    "Océan": ("bleu foncé", "bleu", "turquoise foncé", "bleu moyen", "bleu clair", "blanc"),
    "Forêt": ("vert foncé", "marron", "vert", "beige foncé", "vert clair", "beige"),
    "Automne": ("marron", "rouge foncé", "rouge", "orange", "jaune", "beige"),
    "Bonbon": ("violet", "magenta", "rose foncé", "turquoise foncé", "rose", "jaune", "blanc"),
    "Désert": ("marron", "beige foncé", "orange", "beige", "jaune", "blanc"),
    "Espace": ("noir", "bleu foncé", "gris foncé", "bleu", "gris clair", "blanc"),
    "Couleurs vives": ("noir", "bleu", "rouge", "vert", "orange", "jaune", "blanc"),
    "Noir et blanc": ("noir", "gris foncé", "gris clair", "blanc"),
}


def lightness(value: str) -> float:
    """Clarté perçue, de 0 (noir) à 1 (blanc)."""
    text = value.lstrip("#")
    red, green, blue = (int(text[i : i + 2], 16) / 255 for i in (0, 2, 4))
    return float((0.2126 * red**2.2 + 0.7152 * green**2.2 + 0.0722 * blue**2.2) ** (1 / 2.2))


def used_colors(model: BrickModel) -> list[dict[str, Any]]:
    """Couleurs du modèle, la plus employée d'abord."""
    counts = Counter(b.color_code for b in model.bricks)
    first = {b.color_code: b for b in reversed(model.bricks)}
    return [
        {
            "code": code,
            "name": first[code].color_name,
            "value": first[code].color_value,
            "count": count,
        }
        for code, count in counts.most_common()
    ]


def match(model: BrickModel, name: str) -> dict[int, Color]:
    """Couleur de remplacement de chaque couleur du modèle, pour une palette toute faite."""
    try:
        wanted = [resolve_color(c) for c in PALETTES[name]]
    except KeyError:
        known = ", ".join(PALETTES)
        raise NotFoundError(f"palette inconnue : {name} (palettes : {known})") from None
    wanted.sort(key=lambda c: lightness(c.value))
    colors = sorted(used_colors(model), key=lambda c: lightness(c["value"]))
    if len(colors) == 1:  # une seule couleur : la plus franche, au milieu
        return {colors[0]["code"]: wanted[len(wanted) // 2]}
    span = (len(wanted) - 1) / (len(colors) - 1)
    return {c["code"]: wanted[round(n * span)] for n, c in enumerate(colors)}


def suggestions(model: BrickModel) -> list[dict[str, Any]]:
    """Toutes les palettes, déjà appliquées à ce modèle : pour l'aperçu immédiat."""
    return [
        {
            "name": name,
            "changes": {
                str(old): {"code": new.code, "name": new.name, "value": new.value}
                for old, new in match(model, name).items()
            },
        }
        for name in PALETTES
    ]


def recolor(
    model: BrickModel, changes: Mapping[int | str, int | str], root: Path | None = None
) -> tuple[BrickModel, list[str]]:
    """Même modèle dans d'autres couleurs, et la liste des remplacements faits.

    ``changes`` : ancienne couleur vers nouvelle, par nom ou par code.
    """
    present = {b.color_code: b.color_name for b in model.bricks}
    table: dict[int, Color] = {}
    for old, new in changes.items():
        source, target = resolve_color(old, root), resolve_color(new, root)
        if source.code not in present:
            names = ", ".join(sorted(present.values()))
            raise NotFoundError(f"ce modèle n'a pas de {source.name} (ses couleurs : {names})")
        if source.code != target.code:
            table[source.code] = target
    if not table:
        raise BrickFactoryError("aucune couleur ne change")

    def turn(brick: PlacedBrick) -> PlacedBrick:
        color = table.get(brick.color_code)
        if color is None:
            return brick
        update = {
            "color_code": color.code, "color_name": color.name, "color_value": color.value,
        }  # fmt: skip
        return brick.model_copy(update=update)

    done = [f"{present[old]} devient {new.name}" for old, new in table.items()]
    return model.model_copy(update={"bricks": [turn(b) for b in model.bricks]}), done


def recolor_version(
    store: Store,
    version: Version,
    library: LDrawLibrary | None = None,
    *,
    palette: str | None = None,
    changes: Mapping[int | str, int | str] | None = None,
) -> tuple[Version, list[str]]:
    """Enregistre une version recolorée. Rien d'autre ne change : ni pièces, ni étapes."""
    from brick_factory.engine.generate import GENERATION_FILE
    from brick_factory.fabrication.build import is_coupons

    if (palette is None) == (not changes):
        raise BrickFactoryError("donner soit une palette, soit des couleurs à remplacer")
    if is_coupons(store, version):
        raise BrickFactoryError("une plaque de calibration garde sa couleur")
    model = store.load_model(version)
    if palette is not None:
        changes = {old: new.code for old, new in match(model, palette).items()}
    changed, done = recolor(model, changes or {}, library.root if library else None)
    label = f"Palette « {palette} »" if palette else "Autres couleurs"
    note = f"{label}, depuis la version {version.number} : {', '.join(done)}"
    ldraw = changed.to_ldraw(library)
    files: dict[str, str | bytes] = dict(store.attachments(version))
    if GENERATION_FILE in files:  # refait plus tard, le modèle gardera ces couleurs
        about = json.loads(files[GENERATION_FILE])
        if "options" in about:
            before = {int(k): v for k, v in about["options"].get("recolor", {}).items()}
            swaps = {
                resolve_color(a).code: resolve_color(b).code for a, b in (changes or {}).items()
            }
            after = {old: swaps.get(new, new) for old, new in before.items()}
            about["options"]["recolor"] = {**swaps, **after}
            files[GENERATION_FILE] = json.dumps(about, ensure_ascii=False, indent=1)
    return store.add_version(version.project_id, changed, ldraw, note, files), done
