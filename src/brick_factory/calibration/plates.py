"""Mise en plateau des éprouvettes et écriture des fichiers à imprimer.

Pour un modèle (M1, M2, M3), on écrit dans ``<sortie>/<modèle>/`` :

- ``stl/<code>.stl`` : une éprouvette par fichier ;
- ``<modèle>-<orientation>-plateau<n>.3mf`` : les éprouvettes rangées sur le
  plateau de la X2D (un fichier par plateau, prêt pour Bambu Studio) ;
- ``manifeste.json`` : code → variable, décalage, pièce, réglages de base ;
- ``fiche_mesures.csv`` : la fiche à remplir (protocole de la section 11.2) ;
- ``LISEZMOI.md`` : comment imprimer et mesurer.

Les fichiers générés restent hors Git (``projects/`` est ignoré).
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from brick_factory import __version__
from brick_factory.calibration.coupons import (
    MODEL_TITLES,
    Coupon,
    GridSettings,
    Orientation,
    build_coupon,
    coupons_for,
)
from brick_factory.checks.mesh import check_mesh
from brick_factory.geometry.fabrication import OFFSET_DESCRIPTIONS, FabricationParams

if TYPE_CHECKING:
    import trimesh

BED_MM = (256.0, 256.0)
"""Plateau de la X2D (profil ``bambu_x2d``)."""
BED_MARGIN = 12.0
SPACING = 6.0
"""Espace entre deux éprouvettes (bordure ou brim compris)."""
REPEATS = 5
"""Répétitions de la mesure de force par combinaison (section 11.2)."""
LAYER_HEIGHTS = (0.08, 0.12, 0.16)


@dataclass
class Placement:
    coupon: Coupon
    mesh: trimesh.Trimesh
    plate: int
    x: float
    y: float


def oriented_mesh(coupon: Coupon, base: FabricationParams) -> trimesh.Trimesh:
    """Maillage de l'éprouvette, retrait compensé, posé sur le plateau (Z = 0)."""
    import numpy as np
    import trimesh

    from brick_factory.parts.mesh import to_mesh

    if coupon.orientation is Orientation.DOWN:
        # Retournée : l'arête basse d'origine se retrouve en haut, pas de pied d'éléphant.
        base = base.model_copy(update={"elephant_foot": 0.0})
    fab = coupon.fabrication(base)
    mesh = to_mesh(build_coupon(coupon, base), fab)
    if coupon.orientation is Orientation.DOWN:
        flip = trimesh.transformations.rotation_matrix(np.pi, [1, 0, 0])  # type: ignore[no-untyped-call]
        mesh.apply_transform(flip)
    lo = mesh.bounds[0]
    mesh.apply_translation([0.0, 0.0, -lo[2]])
    return mesh


def pack(
    items: list[tuple[Coupon, trimesh.Trimesh]],
    bed: tuple[float, float] = BED_MM,
    margin: float = BED_MARGIN,
    spacing: float = SPACING,
) -> list[Placement]:
    """Rangement en étagères : les plus grandes d'abord, une rangée après l'autre.

    Renvoie les placements (centre de l'encombrement en X, Y, plateau 1, 2…).
    """
    usable_w = bed[0] - 2 * margin
    usable_h = bed[1] - 2 * margin
    ordered = sorted(items, key=lambda item: (-float(item[1].extents[1]), item[0].code))
    placements: list[Placement] = []
    plate, cursor_x, cursor_y, row_h = 1, 0.0, 0.0, 0.0
    for coupon, mesh in ordered:
        w, h = float(mesh.extents[0]), float(mesh.extents[1])
        if w > usable_w or h > usable_h:
            raise ValueError(f"{coupon.code} ne tient pas sur le plateau ({w:.0f} × {h:.0f} mm)")
        if cursor_x + w > usable_w:
            cursor_x, cursor_y, row_h = 0.0, cursor_y + row_h + spacing, 0.0
        if cursor_y + h > usable_h:
            plate, cursor_x, cursor_y, row_h = plate + 1, 0.0, 0.0, 0.0
        x = margin + cursor_x + w / 2
        y = margin + cursor_y + h / 2
        placements.append(Placement(coupon, mesh, plate, x, y))
        cursor_x += w + spacing
        row_h = max(row_h, h)
    return placements


@dataclass
class GenerationResult:
    model: str
    folder: Path
    coupons: int
    plates: list[Path] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "title": MODEL_TITLES[self.model],
            "folder": str(self.folder),
            "coupons": self.coupons,
            "plates": [p.name for p in self.plates],
            "problems": self.problems,
            "ok": not self.problems,
        }


def generate(
    model: str,
    out_dir: Path,
    base: FabricationParams,
    grid: GridSettings | None = None,
) -> GenerationResult:
    """Génère les fichiers d'un modèle de calibration (M1, M2 ou M3)."""
    model = model.upper()
    coupons = coupons_for(model, grid)
    folder = out_dir / model
    stl_dir = folder / "stl"
    stl_dir.mkdir(parents=True, exist_ok=True)
    result = GenerationResult(model, folder, len(coupons))

    meshes: dict[str, trimesh.Trimesh] = {}
    for coupon in coupons:
        mesh = oriented_mesh(coupon, base)
        report = check_mesh(mesh)
        if not report.ok:
            result.problems.append(f"{coupon.code} : {', '.join(report.problems)}")
        mesh.export(stl_dir / f"{coupon.code}.stl", file_type="stl")
        meshes[coupon.code] = mesh

    for orientation in Orientation:
        group = [(c, meshes[c.code]) for c in coupons if c.orientation is orientation]
        if group:
            result.plates += _write_plates(model, orientation, group, folder)

    _write_manifest(model, coupons, base, grid, folder)
    _write_sheet(coupons, folder / "fiche_mesures.csv")
    _write_readme(model, coupons, result, folder / "LISEZMOI.md")
    return result


def _write_plates(
    model: str,
    orientation: Orientation,
    group: list[tuple[Coupon, trimesh.Trimesh]],
    folder: Path,
) -> list[Path]:
    from brick_factory.parts.mesh import export_3mf

    placements = pack(group)
    paths = []
    for plate in sorted({p.plate for p in placements}):
        objects = []
        for p in (p for p in placements if p.plate == plate):
            mesh = p.mesh.copy()
            lo, hi = mesh.bounds
            mesh.apply_translation([p.x - (lo[0] + hi[0]) / 2, p.y - (lo[1] + hi[1]) / 2, 0.0])
            objects.append((p.coupon.code, mesh))
        tag = "tenons-haut" if orientation is Orientation.UP else "tenons-bas"
        path = folder / f"{model}-{tag}-plateau{plate}.3mf"
        export_3mf(objects, path)
        paths.append(path)
    return paths


def _write_manifest(
    model: str,
    coupons: list[Coupon],
    base: FabricationParams,
    grid: GridSettings | None,
    folder: Path,
) -> None:
    manifest = {
        "model": model,
        "title": MODEL_TITLES[model],
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "brick_factory_version": __version__,
        "base_fabrication": base.summary(),
        "grid": {
            "step": grid.step if grid else None,
            "count": grid.count if grid else None,
            "centers": dict(grid.centers) if grid else {},
        },
        "variables": {k: v for k, v in OFFSET_DESCRIPTIONS.items()},
        "coupons": [c.as_dict() for c in coupons],
    }
    (folder / "manifeste.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )


SHEET_COLUMNS = [
    "code",
    "variable",
    "decalage_mm",
    "orientation",
    "hauteur_couche_mm",
    "cote_mesuree_mm",
    *(f"force_imprime_sur_lego_N_{i}" for i in range(1, REPEATS + 1)),
    *(f"force_lego_sur_imprime_N_{i}" for i in range(1, REPEATS + 1)),
    "ressenti_insertion_1a5",
    "ressenti_tenue_1a5",
    "ressenti_demontage_1a5",
    "notes",
]


def _write_sheet(coupons: list[Coupon], path: Path) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter=";")
        writer.writerow(SHEET_COLUMNS)
        for c in coupons:
            row = [c.code, c.variable, f"{c.offset:+.3f}", c.orientation.value, "0.12"]
            writer.writerow(row + [""] * (len(SHEET_COLUMNS) - len(row)))


def _write_readme(model: str, coupons: list[Coupon], result: GenerationResult, path: Path) -> None:
    lines = [
        f"# {model} — {MODEL_TITLES[model]}",
        "",
        f"{len(coupons)} éprouvettes, {len(result.plates)} plateau(x). "
        "Codes gravés sur chaque pièce.",
        "",
        "## Imprimer",
        "",
        "1. Ouvrir chaque fichier `.3mf` dans Bambu Studio (profil X2D + ABS).",
        "2. Hauteur de couche 0,12 mm pour la première série. Les éprouvettes « tenons en bas »",
        "   (codes en `b`) demandent des supports sous les tenons.",
        f"3. Une fois la meilleure valeur trouvée, réimprimer cette ligne en "
        f"{' / '.join(f'{h:g}' for h in LAYER_HEIGHTS)} mm.",
        "4. Aucune impression ne part sans ton OK : Claude prépare, tu lances.",
        "",
        "## Mesurer (plan v3, section 11.2)",
        "",
        "- Attendre 24 h après l'impression ; mesurer à température ambiante.",
        "- Cotes : 3 mesures, tenons sur deux axes perpendiculaires ; noter la moyenne.",
        f"- Force d'arrachement : {REPEATS} répétitions, imprimé sur LEGO et LEGO sur imprimé.",
        "- Ressenti de 1 à 5 : insertion, tenue, démontage.",
        "- Remplir `fiche_mesures.csv` (séparateur « ; ») ou dicter les valeurs à Claude.",
        "",
        "## Éprouvettes",
        "",
        "| Code | Variable | Décalage (mm) | Pièce | Essai |",
        "|---|---|---|---|---|",
    ]
    for c in coupons:
        lines.append(
            f"| {c.code} | {c.variable} | {c.offset:+.3f} | {c.spec.display_name} | {c.test} |"
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
