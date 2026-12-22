"""Petit catalogue Rebrickable inventé, importé par la vraie bibliothèque."""

from __future__ import annotations

import csv
import gzip
import json
from pathlib import Path
from typing import Any

from brick_factory.sources.rebrickable_catalog import Catalog

TABLES: dict[str, tuple[str, list[tuple[Any, ...]]]] = {
    "themes": ("id,name,parent_id", [(1, "Essais", ""), (2, "Camions", 1)]),
    "colors": (
        "id,name,rgb,is_trans,num_parts,num_sets,y1,y2",
        [
            (0, "Black", "05131D", "False", 1, 1, 1950, 2026),
            (4, "Red", "C91A09", "False", 1, 1, 1950, 2026),
            (7, "Light Gray", "9BA19D", "False", 1, 1, 1950, 2004),
            (14, "Yellow", "F2CD37", "False", 1, 1, 1950, 2026),
            (47, "Trans-Clear", "FCFCFC", "True", 1, 1, 1950, 2026),
            # Même numéro que « Medium_Blue » de LDraw, mais tout autre couleur.
            (73, "Vibrant Yellow", "EBD800", "False", 1, 1, 2000, 2010),
            (1050, "Medium Blue", "5A93DB", "False", 1, 1, 2000, 2026),
        ],
    ),
    "part_categories": ("id,name", [(1, "Bricks")]),
    "parts": (
        "part_num,name,part_cat_id,part_material",
        [
            ("3001", "Brick 2 x 4", 1, "Plastic"),
            ("3024", "Plate 1 x 1", 1, "Plastic"),
            ("9100b", "Machin avec rainure", 1, "Plastic"),
            ("9300", "Rondelle, ancien moule", 1, "Plastic"),
            ("9301", "Rondelle, nouveau moule", 1, "Plastic"),
            ("973pr01c01", "Torso with Arms", 1, "Plastic"),
            ("sticker9", "Sticker Sheet for Set 9001-1", 1, "Plastic"),
        ],
    ),
    "part_relationships": ("rel_type,child_part_num,parent_part_num", [("M", "9301", "9300")]),
    "elements": ("element_id,part_num,color_id,design_id", []),
    "sets": (
        "set_num,name,year,theme_id,num_parts,img_url",
        [
            ("9001-1", "Camion d'essai", 1999, 2, 6, ""),
            ("9002-1", "Grand camion", 2005, 2, 400, ""),
            ("9001-2", "Autre boîte 9001", 1980, 1, 3, ""),
        ],
    ),
    "minifigs": ("fig_num,name,num_parts,img_url", [("fig-1", "Pilote", 1, "")]),
    "inventories": ("id,version,set_num", [(1, 1, "9001-1"), (2, 1, "fig-1")]),
    "inventory_parts": (
        "inventory_id,part_num,color_id,quantity,is_spare,img_url",
        [
            (1, "3001", 4, 2, "False", ""),
            (1, "3024", 7, 3, "False", ""),
            (1, "3024", 7, 1, "True", ""),
            (2, "973pr01c01", 4, 1, "False", ""),
        ],
    ),
    "inventory_sets": ("inventory_id,set_num,quantity", []),
    "inventory_minifigs": ("inventory_id,fig_num,quantity", [(1, "fig-1", 1)]),
}


def build_catalog(folder: Path, relationships: list[tuple[Any, ...]] | None = None) -> Catalog:
    """``relationships`` : liens entre pièces à ajouter, par exemple des liens cassés."""
    from rebrickable.catalog.importers import import_catalog
    from rebrickable.config import Config

    snapshot = folder / ".catalog-snapshots" / "essai"
    snapshot.mkdir(parents=True)
    files = {}
    for name, (header, rows) in TABLES.items():
        if name == "part_relationships":
            rows = rows + (relationships or [])
        files[name] = folder / f"{name}.csv.gz"
        with gzip.open(files[name], "wt", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(header.split(","))
            writer.writerows(rows)
    now = "2026-12-22T00:00:00+00:00"
    import_catalog(files, snapshot / "catalog.sqlite", snapshot_id="essai", retrieved_at=now)
    manifest = {"schema_version": 1, "snapshot_id": "essai", "retrieved_at": now, "files": []}
    (snapshot / "manifest.json").write_text(json.dumps(manifest))
    (folder / ".catalog-active.json").write_text(json.dumps({"snapshot_id": "essai"}))
    return Catalog(Config(database_path=folder / "catalog.sqlite", cache_path=folder / "cache"))
