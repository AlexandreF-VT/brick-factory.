"""Serveur MCP de Brick Factory, sur le SDK officiel (``mcp`` v2, ``MCPServer``).

P0 : squelette branchable sur Claude Desktop / Claude Code, avec des outils de
lecture seule. Les outils métier du plan (section 5.1 : project_create,
set_import, model_generate, print_send…) arrivent à partir de P2.

Règles pour tous les outils :
- renvoyer un résumé court (chiffres, avertissements, lien), jamais de gros fichiers ;
- aucun outil ne peut créer de jeton de validation d'impression.
"""

from __future__ import annotations

from typing import Any

from mcp.server.mcpserver import MCPServer

from brick_factory import __version__, doctor
from brick_factory.fabrication.profiles import list_profiles, load_filament, load_printer
from brick_factory.parts.nominal import NOMINAL

INSTRUCTIONS = """\
Brick Factory fabrique des briques compatibles LEGO en ABS sur une Bambu Lab X2D
et produit leurs notices de montage. Usage strictement personnel.
Commence par system_status pour savoir ce qui est installé.
Aucune impression ne part sans validation explicite d'Alexandre.
"""

mcp = MCPServer(
    name="brick-factory",
    title="Brick Factory",
    version=__version__,
    instructions=INSTRUCTIONS,
)


@mcp.tool()
def system_status() -> dict[str, Any]:
    """État de l'installation : version, plateforme, outils présents ou manquants."""
    checks = doctor.run_checks()
    report = doctor.summary(checks)
    # Résumé court pour Claude : seuls les éléments manquants sont détaillés.
    report["checks"] = [c.as_dict() for c in checks if c.status is not doctor.Status.OK]
    return report


@mcp.tool()
def nominal_dimensions() -> dict[str, float]:
    """Cotes nominales du système de briques, en millimètres (plan v3, section 6.1)."""
    return NOMINAL.as_dict()


@mcp.tool()
def profiles_list() -> dict[str, Any]:
    """Profils machine et filament disponibles, avec leurs valeurs principales."""
    printers = [load_printer(p).model_dump(mode="json") for p in list_profiles("printers")]
    filaments = [load_filament(f).model_dump(mode="json") for f in list_profiles("filaments")]
    return {"printers": printers, "filaments": filaments}


@mcp.tool()
def parts_catalog(family: str | None = None) -> dict[str, Any]:
    """Pièces paramétriques disponibles (identifiant, numéro LDraw, nom), filtrables par famille."""
    from brick_factory.parts.catalog import catalog

    specs = [s for s in catalog() if family is None or s.family.value == family]
    return {
        "count": len(specs),
        "families": sorted({s.family.value for s in catalog()}),
        "parts": [
            {"id": s.part_id, "ldraw": s.ldraw_id, "name": s.display_name, "wave": s.wave}
            for s in specs
        ],
    }


@mcp.tool()
def part_build(part: str, nominal: bool = False, filament: str = "abs_generic") -> dict[str, Any]:
    """Génère le STL d'une pièce (identifiant ``brick_2x4`` ou numéro LDraw ``3001``).

    Pièce paramétrique si elle est au catalogue, sinon conversion de la pièce
    LDraw avec connecteurs calibrés. Renvoie le chemin du fichier et les contrôles.
    """
    from brick_factory.checks.mesh import check_mesh
    from brick_factory.config import get_settings
    from brick_factory.geometry.fabrication import resolve
    from brick_factory.parts.builder import build_part
    from brick_factory.parts.mesh import export_stl
    from brick_factory.sources.ldraw_geometry import LDrawLibrary

    root = doctor.ldraw_root()
    fab = resolve(nominal=nominal, filament=filament)
    built = build_part(part, fab, LDrawLibrary(root) if root else None)
    path = export_stl(built.mesh, get_settings().projects_dir / "parts" / f"{built.part_id}.stl")
    return {
        "part": built.part_id,
        "name": built.name,
        "method": built.method,
        "file": str(path),
        "fabrication": fab.source,
        "warnings": built.warnings,
        "checks": check_mesh(built.mesh).as_dict(),
    }


@mcp.tool()
def calibration_generate(model: str = "M1", filament: str = "abs_generic") -> dict[str, Any]:
    """Génère une plaque d'éprouvettes de calibration (M1, M2 ou M3).

    Écrit STL, 3MF par plateau, manifeste et fiche de mesures dans
    ``projects/calibration/<modèle>/``. N'imprime rien.
    """
    from brick_factory.calibration.plates import generate
    from brick_factory.config import get_settings
    from brick_factory.geometry.fabrication import resolve

    fab = resolve(filament=filament)
    result = generate(model, get_settings().projects_dir / "calibration", fab)
    return result.summary()


def main() -> None:
    """Point d'entrée ``brick-factory-mcp`` (transport stdio, pour Claude Desktop)."""
    mcp.run("stdio")


if __name__ == "__main__":  # pragma: no cover
    main()
