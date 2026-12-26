"""Sortie d'un modèle vers BrickLink Studio, Rebrickable et BrickLink.

- Studio ouvre le format LDraw (``.ldr``) : le modèle complet, avec ses étapes.
- Rebrickable lit une liste ``Part,Color,Quantity``, avec ses propres numéros.
- BrickLink lit une liste de recherche XML (« Wanted List »), avec ses propres couleurs.

Les pièces y sont désignées par leur numéro officiel : c'est ce qui permet de comparer avec
de vraies LEGO. Ce qui n'a pas d'équivalent sûr est signalé, jamais deviné.
"""

from __future__ import annotations

import csv
import io
import re
import sqlite3
from collections import Counter
from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from xml.etree import ElementTree as ET

from brick_factory import shapes
from brick_factory.errors import BrickFactoryError
from brick_factory.parts.colors import Color, palette
from brick_factory.project.model import BrickModel
from brick_factory.project.store import Store, Version

Format = Literal["studio", "rebrickable", "bricklink"]
FORMATS: tuple[Format, ...] = ("studio", "rebrickable", "bricklink")
_SUFFIX = {"studio": "studio.ldr", "rebrickable": "rebrickable.csv", "bricklink": "bricklink.xml"}

#: Couleurs LDraw → BrickLink, d'après le tableau comparatif du wiki LDraw
#: (https://wiki.ldraw.org/wiki/User:Owen_Burgoyne/LDraw_Colour_Comparison_Chart).
BRICKLINK_COLORS = {
    0: 11, 1: 7, 2: 6, 3: 39, 4: 5, 5: 47, 6: 8, 7: 9, 8: 10, 9: 62, 10: 36, 11: 40, 12: 25,
    13: 23, 14: 3, 15: 1, 17: 38, 18: 33, 19: 2, 20: 44, 21: 46, 22: 24, 23: 109, 25: 4, 26: 71,
    27: 34, 28: 69, 29: 104, 30: 157, 31: 154, 33: 14, 34: 20, 35: 108, 36: 17, 37: 50, 38: 18,
    39: 113, 40: 13, 41: 74, 42: 16, 43: 15, 44: 114, 45: 107, 46: 19, 47: 12, 52: 51, 54: 121,
    57: 98, 60: 57, 61: 52, 62: 64, 63: 82, 64: 122, 68: 96, 69: 93, 70: 88, 71: 86, 72: 85,
    73: 42, 74: 37, 77: 56, 78: 90, 79: 60, 80: 67, 81: 70, 82: 65, 84: 150, 85: 89, 86: 91,
    89: 97, 92: 28, 100: 26, 110: 43, 112: 73, 115: 76, 118: 41, 120: 35, 125: 32, 134: 84,
    135: 66, 137: 78, 142: 61, 148: 77, 150: 119, 151: 99, 178: 81, 179: 95, 183: 83, 191: 110,
    212: 105, 216: 27, 226: 103, 232: 87, 272: 63, 288: 80, 294: 118, 297: 115, 308: 120,
    313: 72, 320: 59, 321: 153, 322: 156, 323: 152, 326: 158, 329: 159, 330: 155, 334: 21,
    335: 58, 351: 94, 366: 29, 373: 54, 378: 48, 379: 55, 383: 22, 450: 106, 462: 31, 484: 68,
    503: 49,
}  # fmt: skip

#: Pièces du catalogue que Rebrickable range sous un autre numéro (vérifié le 26/12/2026) :
#: le moule le plus courant dans les sets.
_REBRICKABLE_PARTS = {
    "4073": "6141", "4032": "4032a", "3040": "3040b", "4287": "4287b", "3747": "3747b",
}  # fmt: skip
#: Couleur LDraw dont le numéro désigne autre chose chez Rebrickable, sans catalogue pour trancher.
_AMBIGUOUS = frozenset({57})
#: « [No Color/Any Color] » chez Rebrickable.
_NO_COLOR = 9999


@dataclass(frozen=True, slots=True)
class Export:
    """Fichier prêt à donner, et ce qu'il faut en savoir."""

    format: Format
    name: str
    content: str
    pieces: int
    """Pièces écrites dans le fichier."""
    notes: list[str] = field(default_factory=list)


def export(store: Store, version: Version, wanted: Format) -> Export:
    """Fichier du modèle pour ``wanted``."""
    if shapes.is_shape(store, version):
        raise BrickFactoryError("une forme lisse n'a pas de briques à exporter")
    model = store.load_model(version)
    name = f"{version.project_id}-v{version.number:03d}-{_SUFFIX[wanted]}"
    if wanted == "studio":
        notes = _embedded_note(model)
        return Export(wanted, name, store.load_ldraw(version), len(model.bricks), notes)
    rows = Counter(
        (b.ldraw_id, b.color_code)
        for b in model.bricks
        if f"{b.ldraw_id}.dat" not in model.embedded
    )
    write = _rebrickable if wanted == "rebrickable" else _bricklink
    content, notes = write(rows)
    left = len(model.bricks) - rows.total()
    if left:
        notes.append(f"{_pieces(left)} propre(s) à ce modèle, sans numéro officiel : à part")
    return Export(wanted, name, content, rows.total(), notes)


def save(store: Store, version: Version, wanted: Format) -> tuple[Path, Export]:
    """Écrit le fichier dans ``projects/<projet>/exports/``."""
    made = export(store, version, wanted)
    folder = store.settings.projects_dir / version.project_id / "exports"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / made.name
    path.write_text(made.content, encoding="utf-8", newline="")
    return path, made


def _pieces(count: int) -> str:
    return f"{count} pièce" + ("s" if count > 1 else "")


def _embedded_note(model: BrickModel) -> list[str]:
    own = sum(f"{b.ldraw_id}.dat" in model.embedded for b in model.bricks)
    return [f"{_pieces(own)} propre(s) à ce modèle, jointe(s) au fichier"] if own else []


# --- Rebrickable -------------------------------------------------------------------------


def _rebrickable(rows: Counter[tuple[str, int]]) -> tuple[str, list[str]]:
    parts, checked = _rebrickable_parts({part for part, _ in rows})
    colors = _rebrickable_colors({color for _, color in rows})
    lines: Counter[tuple[str, int]] = Counter()
    unsure: set[str] = set()
    for (part, color), count in rows.items():
        number, shade = parts[part], colors[color]
        if number is None or shade is None:
            unsure.add(part)
        lines[number or part, _NO_COLOR if shade is None else shade] += count
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(("Part", "Color", "Quantity"))
    writer.writerows((part, color, count) for (part, color), count in sorted(lines.items()))
    notes = []
    if unsure:
        notes.append(f"à vérifier chez Rebrickable : {_listed(unsure)}")
    if not checked:
        notes.append("numéros non vérifiés : le catalogue Rebrickable n'est pas téléchargé")
    return out.getvalue(), notes


def _rebrickable_parts(parts: set[str]) -> tuple[dict[str, str | None], bool]:
    """Numéro Rebrickable de chaque pièce (``None`` : absent), et s'il a pu être vérifié."""
    known = {part: _REBRICKABLE_PARTS.get(part, part) for part in parts}
    try:
        from brick_factory.sources.rebrickable_catalog import Catalog

        path, _ = Catalog().snapshot()
        with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as db:
            return {part: _in_catalog(db, number) for part, number in known.items()}, True
    except (BrickFactoryError, ImportError, sqlite3.Error):
        return dict(known), False


def _in_catalog(db: sqlite3.Connection, number: str) -> str | None:
    """Ce numéro s'il existe, sinon son moule (a, b, c…) le plus employé dans les sets."""
    if db.execute("SELECT 1 FROM parts WHERE part_num = ?", (number,)).fetchone():
        return number
    base = re.sub(r"(?<=\d)[a-z]$", "", number)
    molds = [base, *(f"{base}{letter}" for letter in "abcdef")]
    found = db.execute(
        "SELECT p.part_num FROM parts p WHERE p.part_num IN "
        f"({','.join('?' * len(molds))}) ORDER BY "
        "(SELECT COUNT(*) FROM inventory_parts i WHERE i.part_num = p.part_num) DESC LIMIT 1",
        molds,
    ).fetchone()
    return str(found[0]) if found else None


def _rebrickable_colors(codes: set[int]) -> dict[int, int | None]:
    colors = _palette()
    wanted = [colors[code] for code in codes if code in colors]
    try:
        from brick_factory.sources.rebrickable_catalog import Catalog

        found = Catalog().color_ids(wanted)
    except (BrickFactoryError, ImportError, sqlite3.Error):
        # Presque tous les numéros sont communs aux deux.
        found = {c.code: None if c.code in _AMBIGUOUS else c.code for c in wanted}
    return {code: found.get(code) for code in codes}


# --- BrickLink ---------------------------------------------------------------------------


def _bricklink(rows: Counter[tuple[str, int]]) -> tuple[str, list[str]]:
    root = ET.Element("INVENTORY")
    unknown: set[int] = set()
    for (part, color), count in sorted(rows.items()):
        item = ET.SubElement(root, "ITEM")
        ET.SubElement(item, "ITEMTYPE").text = "P"
        ET.SubElement(item, "ITEMID").text = part
        if color in BRICKLINK_COLORS:
            ET.SubElement(item, "COLOR").text = str(BRICKLINK_COLORS[color])
        else:
            unknown.add(color)
        ET.SubElement(item, "MINQTY").text = str(count)
    ET.indent(root)
    notes = []
    if unknown:
        colors = _palette()
        names = [colors[c].name if c in colors else f"couleur {c}" for c in unknown]
        notes.append(f"couleur laissée libre, sans équivalent BrickLink : {_listed(names)}")
    return ET.tostring(root, encoding="unicode") + "\n", notes


def _palette() -> dict[int, Color]:
    from brick_factory import doctor

    return palette(doctor.ldraw_root())


def _listed(names: Iterable[str]) -> str:
    ordered = sorted(names)
    more = f" et {len(ordered) - 5} autres" if len(ordered) > 5 else ""
    return ", ".join(ordered[:5]) + more


def describe(store: Store, version: Version) -> list[dict[str, Any]]:
    """Les exports possibles, pour la page de l'app."""
    url = f"/api/projects/{version.project_id}/versions/{version.number}/export"
    made = [export(store, version, wanted) for wanted in FORMATS]
    return [
        {"format": m.format, "name": m.name, "pieces": m.pieces, "notes": m.notes,
         "url": f"{url}/{m.format}"}
        for m in made
    ]  # fmt: skip
