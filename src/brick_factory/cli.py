"""Ligne de commande ``bf`` (alias ``brick-factory``)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer

from brick_factory import __version__, doctor
from brick_factory.config import get_settings
from brick_factory.parts.nominal import NOMINAL
from brick_factory.sources import setup as data_setup

if TYPE_CHECKING:
    from brick_factory.checks.report import ModelCheck
    from brick_factory.sources.ldraw_geometry import LDrawLibrary

app = typer.Typer(
    help="Brick Factory : briques compatibles LEGO imprimées en 3D et notices de montage.",
    no_args_is_help=True,
    add_completion=False,
)
setup_app = typer.Typer(help="Télécharger les données externes (LDraw, Rebrickable).")
serve_app = typer.Typer(help="Lancer les serveurs locaux (MCP, API + visionneuse).")
part_app = typer.Typer(help="Pièces paramétriques : catalogue, génération, vérification.")
calibration_app = typer.Typer(help="Calibration : éprouvettes M1 à M4, notes, réglages.")
set_app = typer.Typer(help="Sets LEGO existants : recherche et import (usage personnel).")
model_app = typer.Typer(help="Modèles : décomposer une forme 3D en briques, contrôler.")
photo_app = typer.Typer(help="Photos : contrôle, et objet 3D par un service en ligne.")
printer_app = typer.Typer(help="Imprimante : état, envoi d'un plateau validé, arrêt.")
backup_app = typer.Typer(help="Sauvegardes : créer, lister, restaurer.")
mac_app = typer.Typer(help="App Mac : installer, ouvrir.")
guide_app = typer.Typer(help="Parcours « Nouveau projet » de l'app.")
app.add_typer(guide_app, name="guide", hidden=True)
remix_app = typer.Typer(help="Variantes, « avec mes pièces » et mécanismes demandés dans l'app.")
app.add_typer(remix_app, name="remix", hidden=True)
giant_app = typer.Typer(help="Sets géants : taille, solidité, sections.")
app.add_typer(giant_app, name="giant")
app.add_typer(backup_app, name="backup")
app.add_typer(mac_app, name="app")
app.add_typer(printer_app, name="printer")
app.add_typer(set_app, name="set")
app.add_typer(model_app, name="model")
app.add_typer(photo_app, name="photo")
app.add_typer(setup_app, name="setup")
app.add_typer(serve_app, name="serve")
app.add_typer(part_app, name="part")
app.add_typer(calibration_app, name="calibration")

NominalOption = Annotated[
    bool, typer.Option("--nominal", help="Géométrie nominale pure (sans retrait ni chanfrein).")
]
FilamentOption = Annotated[str, typer.Option(help="Profil filament (profiles/filaments).")]
CalibrationOption = Annotated[
    Path | None, typer.Option(help="Profil calibré (.toml), prioritaire sur le filament.")
]

_MARK = {
    doctor.Status.OK: "[ok]",
    doctor.Status.MISSING: "[--]",
    doctor.Status.OPTIONAL: "[..]",
}


@app.command()
def version() -> None:
    """Affiche la version."""
    typer.echo(__version__)


@app.command("doctor")
def doctor_cmd(
    as_json: Annotated[bool, typer.Option("--json", help="Sortie JSON.")] = False,
    strict: Annotated[
        bool, typer.Option("--strict", help="Code de sortie 1 s'il manque quelque chose.")
    ] = False,
) -> None:
    """Vérifie l'installation : bibliothèques, données, programmes externes."""
    checks = doctor.run_checks()
    if as_json:
        typer.echo(json.dumps(doctor.summary(checks), ensure_ascii=False, indent=2))
    else:
        category = ""
        for check in checks:
            if check.category != category:
                category = check.category
                typer.echo(f"\n{category.upper()}")
            typer.echo(
                f"  {_MARK[check.status]} {check.name:<22} {check.detail}  ({check.needed_for})"
            )
        missing = sum(c.status is doctor.Status.MISSING for c in checks)
        typer.echo(f"\n{len(checks) - missing}/{len(checks)} éléments prêts.")
        _show_advice(checks)
    if strict and any(c.status is doctor.Status.MISSING for c in checks):
        raise typer.Exit(1)


def _show_advice(checks: list[doctor.Check]) -> None:
    """Ce qu'il y a à faire, en clair : le même texte que la page Dépannage de l'app."""
    from brick_factory.guide.help import State, topics

    todo = [t for t in topics(get_settings(), checks) if t.state in (State.BLOCKED, State.ADVISED)]
    if not todo:
        typer.echo("Tout est en ordre.")
        return
    typer.echo("\nÀ FAIRE")
    for topic in todo:
        typer.echo(f"  {topic.title}\n    {topic.effect}\n    {topic.fix}")
        if topic.command:
            typer.echo(f"    {topic.command}")


@remix_app.command("run")
def remix_run(project: Annotated[str, typer.Argument(help="Identifiant du projet.")]) -> None:
    """Refait un modèle comme demandé dans l'app (lancé par l'app, pas à la main)."""
    from brick_factory import doctor, remix
    from brick_factory.errors import BrickFactoryError
    from brick_factory.project.store import Store
    from brick_factory.sources.ldraw_geometry import open_library

    settings = get_settings()
    root = doctor.ldraw_root(settings)
    try:
        remix.run(Store(settings), project, open_library(root) if root else None)
    except BrickFactoryError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error


@giant_app.command("run", hidden=True)
def giant_run(name: Annotated[str, typer.Argument(help="Identifiant du set géant.")]) -> None:
    """Calcule un set géant demandé dans l'app (lancé par l'app, pas à la main)."""
    from brick_factory import giants
    from brick_factory.errors import BrickFactoryError
    from brick_factory.project.store import Store

    try:
        giants.run(Store(get_settings()), name, lambda text: print(text, flush=True))
    except BrickFactoryError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error


@giant_app.command("tree")
def giant_tree(
    name: Annotated[str, typer.Argument(help="Nom du set géant.")],
    height: Annotated[float, typer.Option(help="Hauteur en mètres, de 0,5 à 10.")] = 6.0,
    outdoor: Annotated[bool, typer.Option(help="Monté dehors, au vent.")] = False,
) -> None:
    """Dessine un arbre géant et calcule sa solidité une fois monté."""
    from pydantic import ValidationError

    from brick_factory import giants
    from brick_factory.errors import BrickFactoryError
    from brick_factory.project.store import Store

    store = Store(get_settings())
    try:
        wish = giants.Wish(
            name=name, height_m=height, tree=giants.Tree(),
            place="extérieur" if outdoor else "intérieur",
        )  # fmt: skip
        found = giants.start(store, wish)
        typer.echo("Calcul en cours : une à cinq minutes.")
        while found["status"] == "running":
            found = giants.wait(store, name, 60)
            typer.echo(f"  {found.get('progress', found['status'])}")
    except ValidationError as error:
        typer.echo("hauteur ou nom refusé : de 0,5 à 10 m, 60 lettres au plus", err=True)
        raise typer.Exit(1) from error
    except BrickFactoryError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    if found["status"] != "done":
        typer.echo(found["error"], err=True)
        raise typer.Exit(1)
    solid = found["solidity"]
    typer.echo(f"{'Tient' if solid['holds'] else 'NE TIENT PAS'} : {found['about']}")
    typer.echo(f"{found['kg']:g} kg de briques, environ {found['pieces']} pièces")
    for text in (*solid["problems"], *solid["warnings"]):
        typer.echo(f"  - {text}")


@guide_app.command("run")
def guide_run(journey: Annotated[str, typer.Argument(help="Identifiant du parcours.")]) -> None:
    """Déroule un parcours créé dans l'app (lancé par l'app, pas à la main)."""
    from brick_factory.errors import BrickFactoryError
    from brick_factory.guide.journey import run

    try:
        run(get_settings(), journey)
    except BrickFactoryError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error


@app.command()
def paths() -> None:
    """Affiche les dossiers utilisés (données, cache, projets, profils)."""
    settings = get_settings()
    for name in ("data_dir", "cache_dir", "projects_dir", "profiles_dir"):
        typer.echo(f"{name:<13} {getattr(settings, name)}")


@app.command()
def nominal() -> None:
    """Affiche les cotes nominales du système (mm)."""
    for key, value in NOMINAL.as_dict().items():
        typer.echo(f"{key:<22} {value:g}")


@setup_app.command("ldraw")
def setup_ldraw(
    library_version: Annotated[
        str, typer.Option("--version", help="Version de la bibliothèque (ex. 2026-01).")
    ] = "complete",
) -> None:
    """Télécharge la bibliothèque de pièces LDraw (~100 Mo, via pyldraw3)."""
    try:
        command = data_setup.ldraw_download_command(library_version)
    except data_setup.MissingDependencyError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(2) from error
    raise typer.Exit(data_setup.run(command))


@setup_app.command("catalog")
def setup_catalog(
    force: Annotated[bool, typer.Option(help="Retélécharger même si à jour.")] = False,
) -> None:
    """Télécharge le catalogue Rebrickable hors ligne (via la bibliothèque rebrickable)."""
    from brick_factory.errors import BrickFactoryError
    from brick_factory.sources.rebrickable_catalog import refresh

    try:
        code = refresh(force)
    except BrickFactoryError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(2) from error
    raise typer.Exit(code)


@serve_app.command("mcp")
def serve_mcp() -> None:
    """Lance le serveur MCP sur stdio (c'est Claude Desktop / Claude Code qui l'appelle)."""
    from brick_factory.mcp_server.server import main

    main()


@serve_app.command("api")
def serve_api(
    host: Annotated[str | None, typer.Option(help="Adresse d'écoute.")] = None,
    port: Annotated[int | None, typer.Option(help="Port.")] = None,
) -> None:
    """Lance l'API locale et la visionneuse compilée (viewer/dist)."""
    import uvicorn

    from brick_factory.api.app import create_app

    settings = get_settings()
    uvicorn.run(
        create_app(settings),
        host=host or settings.api_host,
        port=port or settings.api_port,
        timeout_graceful_shutdown=1,  # le flux /api/events ne se termine jamais seul
    )


@app.command()
def preview(
    part: Annotated[str, typer.Argument(help="Identifiant (brick_2x4) ou numéro LDraw.")],
    color: Annotated[str, typer.Option(help="Nom français ou code LDraw.")] = "rouge",
) -> None:
    """Montre une pièce dans la visionneuse (même chose que l'outil MCP preview_open)."""
    from mcp.server.mcpserver.exceptions import ToolError

    from brick_factory.mcp_server.server import preview_open

    try:
        result = preview_open(part=part, color=color)
    except ToolError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    typer.echo(f"{result['showing']} → {result['url']} (navigateur : {result['browser']})")


@app.command()
def connect() -> None:
    """Branche Claude Desktop sur Brick Factory et affiche la commande pour Claude Code."""
    from brick_factory.errors import BrickFactoryError
    from brick_factory.mcp_server import connect as link

    try:
        command = link.server_command()
        config = link.desktop_config_path()
        changed = link.connect_desktop(config, command)
        tools = link.check_server(command)
    except BrickFactoryError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    typer.echo(f"Claude Desktop : {'branché' if changed else 'déjà branché'} ({config})")
    typer.echo(f"  Le serveur démarre bien : {tools} outils.")
    typer.echo("  Quitter complètement Claude Desktop (Cmd+Q) puis le rouvrir.")
    typer.echo("  Dans une nouvelle conversation : « Quel est l'état de Brick Factory ? »")
    typer.echo("Claude Code :")
    typer.echo(f'  claude mcp add --scope user brick-factory -- "{command}"')


@app.command()
def update() -> None:
    """Met à jour Brick Factory : sauvegarde, code, bibliothèques, visionneuse, app."""
    from brick_factory import update as updating
    from brick_factory.errors import BrickFactoryError

    try:
        updating.update(get_settings(), typer.echo)
    except BrickFactoryError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    typer.echo("À jour. Quitter puis rouvrir Claude (Cmd+Q) et l'app Brick Factory.")


@mac_app.command("install")
def app_install(
    force: Annotated[bool, typer.Option(help="Reconstruire même si rien n'a changé.")] = False,
) -> None:
    """Construit « Brick Factory » et la range dans le dossier Applications."""
    from brick_factory import desktop
    from brick_factory.errors import BrickFactoryError

    try:
        path = desktop.install(typer.echo, force=force)
    except BrickFactoryError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    typer.echo(f"App installée : {path}")


@mac_app.command("open")
def app_open() -> None:
    """Ouvre l'app (ou Cmd+Espace, puis « Brick Factory »)."""
    from brick_factory import desktop

    if not desktop.open_app():
        typer.echo("app pas encore installée : uv run bf app install", err=True)
        raise typer.Exit(1)


@mac_app.command("engine", hidden=True)
def app_engine() -> None:
    """Appelée par l'app : démarre le moteur et donne son adresse (JSON)."""
    from brick_factory import desktop
    from brick_factory.errors import BrickFactoryError

    try:
        typer.echo(json.dumps(desktop.engine(get_settings()), ensure_ascii=False))
    except BrickFactoryError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error


def _megabytes(size: int) -> str:
    return f"{size / 1e6:.1f} Mo".replace(".", ",")


@backup_app.command("create")
def backup_create(
    to: Annotated[
        Path | None, typer.Option(help="Dossier (par défaut : ~/Sauvegardes Brick Factory).")
    ] = None,
    if_due: Annotated[
        bool, typer.Option("--if-due", help="Automatique, une fois par semaine.", hidden=True)
    ] = False,
) -> None:
    """Sauvegarde tous les projets dans un fichier zip. Le fichier .env n'y est pas."""
    from brick_factory.errors import BrickFactoryError
    from brick_factory.project import backup

    try:
        settings = get_settings()
        done = backup.create_if_due(settings) if if_due else backup.create(settings, to)
    except BrickFactoryError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    if done is not None:
        typer.echo(f"{done.path} ({_megabytes(done.size)})")


@backup_app.command("list")
def backup_list() -> None:
    """Liste les sauvegardes, la plus récente d'abord."""
    from brick_factory.project import backup

    settings = get_settings()
    found = backup.listing(settings)
    for one in found:
        kind = "  automatique" if one.auto else ""
        typer.echo(f"{one.created_at:%d/%m/%Y %H:%M}  {_megabytes(one.size):>10}  {one.path}{kind}")
    if not found:
        typer.echo(f"Aucune sauvegarde dans {settings.backup_dir}")


@backup_app.command("restore")
def backup_restore(
    file: Annotated[Path, typer.Argument(help="Fichier zip d'une sauvegarde.")],
    yes: Annotated[bool, typer.Option("--yes", help="Ne pas demander confirmation.")] = False,
) -> None:
    """Remplace tous les projets par ceux d'une sauvegarde (l'état actuel est sauvegardé avant)."""
    from brick_factory.errors import BrickFactoryError
    from brick_factory.project import backup

    if not yes:
        typer.confirm("Remplacer tous les projets actuels par cette sauvegarde ?", abort=True)
    try:
        done = backup.restore(get_settings(), file)
    except BrickFactoryError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    typer.echo(f"{done.projects} projets restaurés (sauvegarde du {done.created_at}).")
    typer.echo(f"  L'état d'avant est gardé dans {done.safety}")
    typer.echo("  Les validations d'impression sont à refaire.")


def _missing_cad() -> None:
    import importlib.util

    if importlib.util.find_spec("cadquery") is None:
        typer.echo("CadQuery manque : uv sync --extra cad", err=True)
        raise typer.Exit(2)


@part_app.command("list")
def part_list(
    family: Annotated[str | None, typer.Option(help="Filtrer par famille (brick, plate…).")] = None,
) -> None:
    """Liste les pièces du catalogue."""
    from brick_factory.parts.catalog import catalog

    specs = [s for s in catalog() if family is None or s.family.value == family]
    for spec in specs:
        typer.echo(f"{spec.part_id:<24} {spec.ldraw_id or '-':<7} {spec.display_name}")
    typer.echo(f"\n{len(specs)} pièces.")


@part_app.command("build")
def part_build(
    part: Annotated[
        str, typer.Argument(help="Identifiant (brick_2x4) ou numéro LDraw (3001, 3659…).")
    ],
    out: Annotated[Path | None, typer.Option(help="Fichier STL de sortie.")] = None,
    nominal: NominalOption = False,
    filament: FilamentOption = "abs_generic",
    calibration: CalibrationOption = None,
    from_ldraw: Annotated[
        bool, typer.Option("--from-ldraw", help="Convertir la pièce LDraw même si paramétrique.")
    ] = False,
) -> None:
    """Génère le STL d'une pièce : paramétrique, sinon conversion LDraw (connecteurs calibrés)."""
    _missing_cad()
    from brick_factory.checks.mesh import check_mesh
    from brick_factory.geometry.fabrication import resolve
    from brick_factory.parts.builder import PartNotFoundError, build_part
    from brick_factory.parts.mesh import export_stl
    from brick_factory.sources.ldraw_geometry import LDrawLibrary

    root = doctor.ldraw_root()
    library = LDrawLibrary(root) if root else None
    fab = resolve(nominal=nominal, filament=filament, calibration=calibration)
    try:
        built = build_part(part, fab, library, prefer_ldraw=from_ldraw)
    except PartNotFoundError as error:
        typer.echo(str(error.args[0]), err=True)
        raise typer.Exit(1) from error
    report = check_mesh(built.mesh)
    path = out or get_settings().projects_dir / "parts" / f"{built.part_id}.stl"
    export_stl(built.mesh, path)
    size = " × ".join(f"{v:.2f}" for v in report.extents_mm)
    method = "paramétrique" if built.method == "parametric" else "conversion LDraw"
    typer.echo(f"{built.name} ({method}) → {path}")
    typer.echo(f"  {size} mm, réglages : {fab.source}")
    for warning in built.warnings:
        typer.echo(f"  ~ {warning}")
    if built.method == "parametric":
        for problem in report.problems:
            typer.echo(f"  ! {problem}")
        if not report.ok:
            raise typer.Exit(1)


@part_app.command("verify")
def part_verify(
    ldraw: Annotated[
        Path | None, typer.Option(help="Bibliothèque LDraw (par défaut : celle de bf doctor).")
    ] = None,
    stl_dir: Annotated[Path | None, typer.Option(help="Écrire aussi les STL ici.")] = None,
    family: Annotated[str | None, typer.Option(help="Seulement cette famille.")] = None,
    as_json: Annotated[bool, typer.Option("--json", help="Sortie JSON.")] = False,
) -> None:
    """Génère tout le catalogue, contrôle les maillages et compare à LDraw."""
    _missing_cad()
    from brick_factory.parts.catalog import catalog
    from brick_factory.parts.verify import verify_parts
    from brick_factory.sources.ldraw_geometry import LDrawLibrary

    root = doctor.find_ldraw_root(ldraw) if ldraw else doctor.ldraw_root()
    library = LDrawLibrary(root) if root else None
    specs = [s for s in catalog() if family is None or s.family.value == family]
    results = verify_parts(specs, library, stl_dir=stl_dir)
    if as_json:
        typer.echo(json.dumps([r.as_dict() for r in results], ensure_ascii=False, indent=2))
    else:
        for r in results:
            mark = "[ok]" if r.ok else "[!!]"
            detail = ""
            if r.ldraw is not None:
                detail = "LDraw Δ " + " ".join(f"{d:+.2f}" for d in r.ldraw.deltas_mm)
            elif r.ldraw_missing:
                detail = "absente de la bibliothèque LDraw"
            problems = "; ".join(r.mesh.problems)
            typer.echo(f"  {mark} {r.spec.part_id:<24} {detail} {problems}")
        compared = sum(r.ldraw is not None for r in results)
        typer.echo(
            f"\n{sum(r.ok for r in results)}/{len(results)} pièces conformes, "
            f"{compared} comparées à LDraw"
            + ("" if library else " (bibliothèque LDraw introuvable : uv run bf setup ldraw)")
            + "."
        )
    if not all(r.ok for r in results):
        raise typer.Exit(1)


@set_app.command("search")
def set_search(
    query: Annotated[str, typer.Argument(help="Numéro ou nom anglais du set.")],
    min_parts: Annotated[int | None, typer.Option(help="Nombre minimal de pièces.")] = None,
    max_parts: Annotated[int | None, typer.Option(help="Nombre maximal de pièces.")] = None,
    limit: Annotated[int, typer.Option(help="Nombre de résultats.", min=1, max=1000)] = 20,
) -> None:
    """Cherche un set dans le catalogue Rebrickable hors ligne."""
    from brick_factory.errors import BrickFactoryError
    from brick_factory.sources.rebrickable_catalog import Catalog

    try:
        found = Catalog().search(query, min_parts=min_parts, max_parts=max_parts, limit=limit)
    except BrickFactoryError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    for s in found.sets:
        typer.echo(f"{s.number:<10} {s.year}  {s.parts:>5} pièces  {s.name}  ({s.theme})")
    typer.echo(f"\n{len(found.sets)} sets affichés sur {found.total}.")


@set_app.command("import")
def set_import(
    number: Annotated[str, typer.Argument(help="Numéro du set (889-1 ou 889).")],
    file: Annotated[
        Path | None, typer.Option(help="Fichier Studio .io, .ldr ou .mpd à la place de l'OMR.")
    ] = None,
    model: Annotated[
        str | None, typer.Option(help="Nom d'un modèle secondaire du set dans l'OMR.")
    ] = None,
) -> None:
    """Importe un set : modèle LDraw de l'OMR, contrôle de l'inventaire, nouveau projet."""
    from brick_factory.errors import BrickFactoryError
    from brick_factory.project.store import Store
    from brick_factory.sources.ldraw_geometry import LDrawLibrary
    from brick_factory.sources.set_import import import_set, instructions_url

    root = doctor.ldraw_root()
    if root is None:
        typer.echo("bibliothèque LDraw absente : lancer uv run bf setup ldraw", err=True)
        raise typer.Exit(1)
    store = Store(get_settings())
    try:
        done = import_set(number, store, LDrawLibrary(root), file=file, model_name=model)
    except BrickFactoryError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    version = done.version
    typer.echo(f"{done.model.title} → projet {version.project_id}, version {version.number}")
    typer.echo(f"  {version.bricks} pièces, {done.model.steps} étapes. {version.note}")
    if done.check is not None:
        check = done.check
        if check.layout == "parts":
            typer.echo("  Pièces seules, non assemblées : aucun modèle 3D dans l'OMR.")
            typer.echo(f"  Notice officielle : {instructions_url(check.set_number)}")
        typer.echo(f"  Inventaire : {check.matched}/{check.official} pièces retrouvées")
        for label, rows in (("manque", check.missing), ("en trop", check.extra)):
            for row in rows:
                typer.echo(f"  ! {label} : {row.count}× {row.part} {row.name}, {row.color}")
        for pair in check.colors:
            typer.echo(f"  ! couleur : {pair.count}× {pair.official}, posée en {pair.model}")
        for pair in check.equivalents:
            typer.echo(f"  ~ {pair.count}× {pair.official} = {pair.model} ({pair.reason})")
    for warning in done.warnings:
        typer.echo(f"  ~ {warning}")


@set_app.command("part")
def set_part(
    project: Annotated[str, typer.Argument(help="Projet du set importé.")],
    part: Annotated[
        str | None, typer.Argument(help="Nom ou numéro de la partie ; sans rien, les liste.")
    ] = None,
) -> None:
    """Liste les parties d'un set importé, ou fait de l'une d'elles un projet à part."""
    from brick_factory.errors import BrickFactoryError
    from brick_factory.project.store import Store
    from brick_factory.sources.ldraw_geometry import LDrawLibrary
    from brick_factory.sources.set_sections import list_sections, make_part

    root = doctor.ldraw_root()
    if root is None:
        typer.echo("bibliothèque LDraw absente : lancer uv run bf setup ldraw", err=True)
        raise typer.Exit(1)
    store, library = Store(get_settings()), LDrawLibrary(root)
    try:
        if part is None:
            listed = list_sections(store, library, project)
            for section in listed.sections:
                inside = f", dans la partie {section.inside}" if section.inside else ""
                copies = f", {section.copies} fois" if section.copies > 1 else ""
                typer.echo(
                    f"{section.number:3} {section.name} : {section.pieces} pièces "
                    f"({', '.join(section.colors)}){copies}{inside}"
                )
            if not listed.sections:
                typer.echo("Le modèle 3D de ce set n'est pas divisé en parties.")
            warnings = listed.warnings
        else:
            done = make_part(store, library, project, part)
            version = done.version
            typer.echo(f"{done.model.title} → projet {version.project_id}, v{version.number}")
            typer.echo(f"  {version.bricks} pièces, {done.model.steps} étapes")
            warnings = done.warnings
    except BrickFactoryError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    for warning in warnings:
        typer.echo(f"  ~ {warning}")


@set_app.command("manual")
def set_manual(
    number: Annotated[str, typer.Argument(help="Numéro du set (8860-1 ou 8860).")],
    url: Annotated[
        list[str] | None,
        typer.Option(help="Adresse d'un PDF, d'un modèle 3D, ou de pages numérisées (répéter)."),
    ] = None,
    show: Annotated[bool, typer.Option("--open", help="Ouvrir le PDF à la fin.")] = False,
) -> None:
    """Cherche et télécharge la notice d'origine : site LEGO, puis Internet Archive."""
    from brick_factory.errors import BrickFactoryError

    try:
        _get_manual(number, url or [], show)
    except BrickFactoryError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error


@set_app.command("links")
def set_links(
    limit: Annotated[
        int | None, typer.Option(help="S'arrêter après ce nombre de sets.", min=1)
    ] = None,
) -> None:
    """Cherche les photos et les notices qui manquent au catalogue (long, reprend seul)."""
    from datetime import UTC, datetime

    from brick_factory.errors import BrickFactoryError
    from brick_factory.guide import catalog as shelves
    from brick_factory.sources import notice_links
    from brick_factory.sources.rebrickable_catalog import Catalog, refresh

    settings = get_settings()
    try:
        catalog = Catalog()
        if datetime.now(UTC) - catalog.snapshot()[1] > notice_links.INDEX_AGE:
            typer.echo("Mise à jour du catalogue des sets")
            refresh()  # en échec, l'ancien catalogue reste en service
        shelves.find_photos(settings, typer.echo)
        notice_links.sweep(settings, catalog, limit=limit, say=typer.echo)
    except BrickFactoryError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error


def _get_manual(number: str, urls: list[str], show: bool) -> None:
    from brick_factory.sources import manuals

    settings = get_settings()
    if urls:
        found = manuals.from_urls(settings, number, urls)
        if isinstance(found, bytes):
            _import_found(number, found)
            return
    else:
        found = manuals.find(settings, number)
    typer.echo(f"Notice trouvée : {found.source}, {found.title or found.set_number}")
    typer.echo(f"  {found.page}")
    for warning in found.warnings:
        typer.echo(f"  ~ {warning}")
    paths = manuals.download(settings, found, lambda name: typer.echo(f"  télécharge {name}"))
    for path in paths:
        typer.echo(f"  → {path}")
        if show:
            typer.launch(str(path))


def _import_found(number: str, data: bytes) -> None:
    """Le fichier trouvé n'est pas une notice : c'est peut-être un modèle 3D."""
    import tempfile

    from brick_factory.errors import BrickFactoryError
    from brick_factory.project.store import Store
    from brick_factory.sources.set_import import import_set

    library = _ldraw_library()
    if library is None:
        raise BrickFactoryError("bibliothèque LDraw absente : lancer uv run bf setup ldraw")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "modele-du-web"
        path.write_bytes(data)
        done = import_set(number, Store(get_settings()), library, file=path)
    typer.echo(f"Modèle 3D importé : projet {done.version.project_id}")


@model_app.command("generate")
def model_generate(
    project: Annotated[str, typer.Argument(help="Projet existant, ou nom d'un nouveau projet.")],
    file: Annotated[
        Path | None, typer.Option(help="Fichier 3D (.stl, .obj, .ply, .glb, .3mf…).")
    ] = None,
    example: Annotated[
        str | None, typer.Option(help="Forme d'exemple : maison, voiture, arbre, boule…")
    ] = None,
    photos: Annotated[
        str | None, typer.Option(help="Nom d'un objet reconstruit par « bf photo model ».")
    ] = None,
    size: Annotated[int, typer.Option(help="Plus grande dimension, en tenons.")] = 24,
    color: Annotated[str | None, typer.Option(help="Une seule couleur.")] = None,
    max_colors: Annotated[int, typer.Option(help="Nombre maximal de teintes.")] = 6,
    slopes: Annotated[bool, typer.Option(help="Employer des pentes.")] = True,
    smooth: Annotated[bool, typer.Option("--smooth", help="Dessus couvert de tuiles.")] = False,
    hollow: Annotated[bool, typer.Option(help="Intérieur creux.")] = True,
    up: Annotated[str, typer.Option(help="Axe vertical du fichier : auto, y ou z.")] = "auto",
    turn: Annotated[
        str | None, typer.Option(help="Rotation sur place, en degrés, ou « auto ».")
    ] = None,
    stretch: Annotated[
        str, typer.Option(help="Proportions : largeur profondeur hauteur, « 1 1 1.2 ».")
    ] = "1 1 1",
    trim: Annotated[float, typer.Option(help="Part de la hauteur retirée en bas, 0 à 0.8.")] = 0,
) -> None:
    """Transforme une forme 3D en briques (nouvelle version du projet)."""
    from pydantic import ValidationError

    from brick_factory.checks.report import check_version
    from brick_factory.engine.generate import Options, generate_version
    from brick_factory.errors import BrickFactoryError
    from brick_factory.project.store import Store

    library = _ldraw_library()
    store = Store(get_settings())
    try:
        label = None
        if photos is not None:
            from brick_factory.sources import photo3d

            if file is not None or example is not None:
                raise BrickFactoryError("donner une seule source : --file, --example ou --photos")
            found, root = photo3d.load(get_settings(), photos)
            file, label = root / photo3d.MODEL, f"photos « {found.name} », essai {found.attempt}"
        options = Options.model_validate(
            {
                "size": size,
                "color": color,
                "max_colors": max_colors,
                "slopes": slopes,
                "finish": "smooth" if smooth else "studs",
                "hollow": hollow,
                "up": up,
                "turn": turn or ("auto" if photos else 0),
                "stretch": stretch.replace(",", " ").split(),
                "trim": trim,
                "seal": photos is not None,
            }
        )
        version, made = generate_version(
            store, project, options, file=file, example=example, label=label, library=library
        )
        check = check_version(store, version, library)
    except ValidationError as error:
        first = error.errors()[0]
        typer.echo(f"réglage {first['loc'][0]} invalide : {first['msg']}", err=True)
        raise typer.Exit(2) from error
    except BrickFactoryError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    typer.echo(f"projet {version.project_id}, version {version.number} : {version.bricks} pièces")
    width, depth, height = (round(v / 10, 1) for v in made.size_mm)
    typer.echo(f"  {width} × {depth} × {height} cm, fidélité {made.fidelity:.0%}")
    typer.echo(f"  couleurs : {', '.join(made.colors)}")
    for warning in made.warnings:
        typer.echo(f"  ~ {warning}")
    _show_check(check)


@photo_app.command("check")
def photo_check(
    photos: Annotated[list[Path], typer.Argument(help="Photos (JPEG, PNG, HEIC…).")],
) -> None:
    """Contrôle des photos avant l'envoi : netteté, taille, lumière, fond. N'envoie rien."""
    from brick_factory.errors import BrickFactoryError
    from brick_factory.sources.photos import best_photo, check_photos

    try:
        checks, _ = check_photos(photos)
    except BrickFactoryError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    for check in checks:
        notes = ", ".join(check.notes) or "rien à signaler"
        typer.echo(f"{check.number}. {check.name} : {check.score:.0%}, {notes}")
    typer.echo(f"La plus nette : {best_photo(checks).number}")


@photo_app.command("model")
def photo_model(
    name: Annotated[str, typer.Argument(help="Nom de l'objet.")],
    photos: Annotated[list[Path], typer.Argument(help="Photos de l'objet.")],
    service: Annotated[str, typer.Option(help="auto, trellis2, trellis ou tripo.")] = "auto",
    main: Annotated[
        int | None, typer.Option(help="Numéro de la photo principale (sinon la plus nette).")
    ] = None,
    crop: Annotated[
        str | None, typer.Option(help="Zone de la photo principale : « 0.2 0.1 0.8 0.9 ».")
    ] = None,
    seed: Annotated[int, typer.Option(help="Autre nombre = autre variante.")] = 0,
) -> None:
    """Envoie des photos à un service en ligne et récupère l'objet en 3D."""
    from pydantic import ValidationError

    from brick_factory.errors import BrickFactoryError
    from brick_factory.sources import photo3d

    try:
        request = photo3d.Request.model_validate(
            {
                "photos": photos,
                "service": service,
                "main": main,
                "crop": crop.replace(",", " ").split() if crop else None,
                "seed": seed,
            }
        )
        done, root = photo3d.reconstruct(
            get_settings(), name, request, lambda text: typer.echo(f"  {text}")
        )
    except ValidationError as error:
        first = error.errors()[0]
        typer.echo(f"réglage {first['loc'][0]} invalide : {first['msg']}", err=True)
        raise typer.Exit(2) from error
    except BrickFactoryError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    for warning in done.warnings:
        typer.echo(f"  ~ {warning}")
    typer.echo(f"Objet « {done.name} », essai {done.attempt}, par {done.service}")
    typer.echo(f"  aperçu : {root / photo3d.PREVIEW}")
    typer.echo(f"→ {root / photo3d.MODEL}")


@model_app.command("check")
def model_check(
    project: Annotated[str, typer.Argument(help="Projet.")],
    version: Annotated[int | None, typer.Option(help="Version (la dernière par défaut).")] = None,
) -> None:
    """Contrôle un modèle : collisions, pièces flottantes, stabilité. Code 1 si erreur."""
    from brick_factory.checks.report import check_version
    from brick_factory.errors import BrickFactoryError
    from brick_factory.project.store import Store

    store = Store(get_settings())
    try:
        target = store.version(project, version)
        check = check_version(store, target, _ldraw_library())
    except BrickFactoryError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    typer.echo(f"projet {target.project_id}, version {target.number} : {check.pieces} pièces")
    _show_check(check)
    if check.status == "error":
        raise typer.Exit(1)


@app.command("notice")
def notice_cmd(
    project: Annotated[
        str, typer.Argument(help="Projet, ou numéro d'un set (889), importé au besoin.")
    ],
    version: Annotated[int | None, typer.Option(help="Version (la dernière par défaut).")] = None,
    page_format: Annotated[
        str | None,
        typer.Option("--format", help="Page en paysage : A4 (par défaut), A5 ou screen (16:9)."),
    ] = None,
    max_pieces: Annotated[
        int | None, typer.Option(help="Pièces par étape, au plus (6 par défaut).", min=1, max=20)
    ] = None,
    restart: Annotated[
        bool, typer.Option("--restart", help="Redécouper, en oubliant les retouches.")
    ] = False,
    show: Annotated[bool, typer.Option("--open", help="Ouvrir le PDF à la fin.")] = False,
    adjustments: Annotated[
        str | None, typer.Option("--adjust", help="Retouches (JSON).", hidden=True)
    ] = None,
    track: Annotated[bool, typer.Option("--track", help="Suivi pour Claude.", hidden=True)] = False,
) -> None:
    """Produit la notice de montage d'un projet ou d'un set, en PDF.

    Pour un set sans modèle 3D, cherche et télécharge sa notice d'origine.
    """
    from pydantic import TypeAdapter, ValidationError

    from brick_factory.errors import BrickFactoryError, NoModelError
    from brick_factory.instructions import build as notices
    from brick_factory.instructions.plan import Adjustment
    from brick_factory.project.store import Store

    store = Store(get_settings())
    target = None

    def progress(done: int, total: int) -> None:
        if track and target is not None:
            notices.track(store, target, pid=os.getpid(), done=done, total=total)
        elif done == total or done % 10 == 0:
            typer.echo(f"  page {done}/{total}")

    try:
        changes = TypeAdapter(list[Adjustment]).validate_json(adjustments or "[]")
        library = _ldraw_library()
        try:
            target = notices.find_version(store, project, version, library)
            notices.check_ready(store, target, library)
        except NoModelError as error:
            typer.echo(f"{error}\nRecherche de la notice d'origine…")
            _get_manual(error.set_number, [], show)
            return
        done = notices.build(
            store,
            target,
            library,
            page_format=page_format,
            max_pieces=max_pieces,
            adjustments=changes,
            restart=restart,
            progress=progress,
        )
    except ValidationError as error:
        typer.echo(f"retouche invalide : {error.errors()[0]['msg']}", err=True)
        raise typer.Exit(2) from error
    except BrickFactoryError as error:
        if track and target is not None:
            notices.track(store, target, error=str(error))
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    if track:
        notices.track(store, target, finished=True)
    typer.echo(f"{done.pages} pages, {done.steps} étapes → {done.pdf}")
    for label, steps in (
        ("pose impossible", done.replay.blocked),
        ("pièce reliée à rien", done.replay.floating),
        ("pièce peu visible", done.replay.hidden),
        ("pose à vérifier", done.replay.unsure),
    ):
        if steps:
            typer.echo(f"  ~ {label} : étape(s) {', '.join(steps)}")
    if show:
        typer.launch(done.pdf)


@app.command("plates")
def plates_cmd(
    project: Annotated[
        str, typer.Argument(help="Projet, ou numéro d'un set (889), importé au besoin.")
    ],
    version: Annotated[int | None, typer.Option(help="Version (la dernière par défaut).")] = None,
    layer: Annotated[
        float | None,
        typer.Option(help="Hauteur de couche en mm : 0.08, 0.12 (d'habitude), 0.16 ou 0.20."),
    ] = None,
    max_pieces: Annotated[
        int | None, typer.Option(help="Pièces par plateau, au plus.", min=1)
    ] = None,
    spares: Annotated[bool, typer.Option(help="Ajouter 5 % de petites pièces.")] = True,
    no_slice: Annotated[
        bool, typer.Option("--no-slice", help="Préparer les plateaux sans les découper.")
    ] = False,
    keep: Annotated[
        bool, typer.Option("--keep", help="Garder les plateaux déjà préparés, découper le reste.")
    ] = False,
    plate: Annotated[
        list[int] | None, typer.Option(help="Découper seulement ce plateau (répétable).")
    ] = None,
    options: Annotated[str | None, typer.Option(help="Options (JSON).", hidden=True)] = None,
    track: Annotated[bool, typer.Option("--track", help="Suivi pour Claude.", hidden=True)] = False,
) -> None:
    """Range les pièces sur des plateaux, une couleur par plateau, et les découpe.

    N'imprime rien : un plateau se valide dans la visionneuse.
    """
    from brick_factory.errors import BrickFactoryError
    from brick_factory.fabrication import build as fabrication
    from brick_factory.fabrication import shopping
    from brick_factory.fabrication.planning import Options
    from brick_factory.instructions.build import find_version
    from brick_factory.project import costs
    from brick_factory.project.store import Store

    store = Store(get_settings())
    target = None

    def progress(stage: str, done: int, total: int) -> None:
        if track and target is not None:
            fabrication.track(store, target, pid=os.getpid(), stage=stage, done=done, total=total)
        elif not track:
            typer.echo(f"  {stage} {done}/{total}")

    try:
        library = _ldraw_library()
        target = find_version(store, project, version, library)
        if not keep:
            wanted = (
                Options.model_validate_json(options)
                if options
                else fabrication.default_options(store, target).model_copy(
                    update={"max_pieces": max_pieces, "spares": spares}
                    | ({"layer_height": layer} if layer else {})
                )
            )
            plan = fabrication.make(store, target, library, wanted, progress)
        if not no_slice:
            plan = fabrication.slice_all(store, target, plate, progress)
        elif keep:
            plan = fabrication.require(store, target)
    except (BrickFactoryError, ValueError) as error:
        if track and target is not None:
            fabrication.track(store, target, error=str(error))
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    if track:
        fabrication.track(store, target, finished=True)
        return
    typer.echo(f"{len(plan.plates)} plateaux → {fabrication.folder(store, target)}")
    for p in plan.plates:
        cut = (
            f"{fabrication.duration(p.sliced.seconds)}, {p.sliced.grams:.0f} g"
            if p.sliced
            else p.error or "pas découpé"
        )
        typer.echo(f"  {p.number:>3}. {p.color_name:<22} {len(p.items):>4} pièces  {cut}")
    typer.echo(f"Coût : {costs.describe(costs.for_plan(store, plan))}")
    for text in shopping.describe(shopping.for_plan(store, plan)):
        typer.echo(text)
    for lost in plan.skipped:
        typer.echo(f"  ! {lost.count}× {lost.part} {lost.name}, {lost.color} : {lost.reason}")
    for warning in plan.warnings:
        typer.echo(f"  ~ {warning}")
    if any(p.error for p in plan.plates):
        raise typer.Exit(1)


@printer_app.command("status")
def printer_status() -> None:
    """État de l'imprimante."""
    from brick_factory.project.prints import PrintDesk
    from brick_factory.project.store import Store

    status = PrintDesk(Store(get_settings())).sync()
    typer.echo(f"{status.adapter} : {status.state.value}, {status.progress:.0%} {status.job or ''}")
    for error in status.errors:
        typer.echo(f"  ! {error}")


@printer_app.command("send")
def printer_send(
    project: Annotated[str, typer.Argument(help="Projet.")],
    plate: Annotated[int, typer.Argument(help="Numéro du plateau.")],
    version: Annotated[int | None, typer.Option(help="Version (la dernière par défaut).")] = None,
    bed_is_clear: Annotated[
        bool, typer.Option("--bed-is-clear", help="Le plateau de l'imprimante est vide.")
    ] = False,
) -> None:
    """Imprime un plateau déjà validé dans la visionneuse."""
    from brick_factory.errors import BrickFactoryError
    from brick_factory.fabrication import build as fabrication
    from brick_factory.project.prints import PrintDesk
    from brick_factory.project.store import Store

    store = Store(get_settings())
    try:
        plan = fabrication.require(store, store.version(project, version))
        sent = PrintDesk(store).send(plan, plate, bed_is_clear)
    except BrickFactoryError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    typer.echo(f"{sent['job']} : impression lancée ({sent['printer']})")


@printer_app.command("stop")
def printer_stop() -> None:
    """Arrête l'impression en cours."""
    from brick_factory.errors import BrickFactoryError
    from brick_factory.project.prints import PrintDesk
    from brick_factory.project.store import Store

    try:
        PrintDesk(Store(get_settings())).stop()
    except BrickFactoryError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    typer.echo("impression arrêtée")


def _ldraw_library() -> LDrawLibrary | None:
    from brick_factory.sources.ldraw_geometry import open_library

    root = doctor.ldraw_root()
    return open_library(root) if root else None


def _show_check(check: ModelCheck) -> None:
    if check.status == "loose":
        typer.echo("  Pièces posées à plat, non assemblées : rien à contrôler.")
        return
    typer.echo(f"  {check.links} liaisons, {check.studs} tenons pris")
    if check.load is not None:
        typer.echo(f"  effort du tenon le plus chargé : {check.load:.0%} de sa limite")
    if check.status == "ok":
        typer.echo("  Contrôles réussis : ni collision, ni pièce flottante.")
    marks = {"error": "!", "warning": "~", "info": "·"}
    for problem in check.problems[:20]:
        typer.echo(f"  {marks[problem.level]} {problem.text}")
    if len(check.problems) > 20:
        typer.echo(f"  … et {len(check.problems) - 20} autres")


@calibration_app.command("generate")
def calibration_generate(
    model: Annotated[str, typer.Argument(help="M1, M2, M3, M4, ou all (M1 à M3).")] = "all",
    out: Annotated[Path | None, typer.Option(help="Dossier de sortie.")] = None,
    filament: FilamentOption = "abs_generic",
    calibration: CalibrationOption = None,
    step: Annotated[float | None, typer.Option(help="Pas de la grille (mm).")] = None,
    count: Annotated[int | None, typer.Option(help="Nombre de valeurs par grille.")] = None,
    center: Annotated[
        list[str] | None,
        typer.Option(help="Centre d'une grille, ex. --center stud=0.05 (répétable)."),
    ] = None,
) -> None:
    """Génère les éprouvettes (STL, 3MF par plateau, manifeste, fiche de mesures)."""
    _missing_cad()
    from brick_factory.calibration.coupons import GridSettings
    from brick_factory.calibration.plates import generate
    from brick_factory.geometry.fabrication import resolve

    centers: dict[str, float] = {}
    for item in center or []:
        name, _, value = item.partition("=")
        try:
            centers[name.strip()] = float(value)
        except ValueError as error:
            typer.echo(f"centre invalide : {item} (attendu : variable=valeur)", err=True)
            raise typer.Exit(2) from error
    grid = GridSettings(step=step, count=count, centers=centers)
    fab = resolve(filament=filament, calibration=calibration)
    folder = out or get_settings().projects_dir / "calibration"
    models = ["M1", "M2", "M3"] if model.lower() == "all" else [model.upper()]
    failed = False
    for name in models:
        try:
            result = generate(name, folder, fab, grid)
        except ValueError as error:
            typer.echo(str(error), err=True)
            raise typer.Exit(2) from error
        typer.echo(f"{name} : {result.coupons} éprouvettes → {result.folder}")
        for plate in result.plates:
            typer.echo(f"  {plate.name}")
        for problem in result.problems:
            typer.echo(f"  ! {problem}")
        failed = failed or bool(result.problems)
    if failed:
        raise typer.Exit(1)


@calibration_app.command("start")
def calibration_start(
    model: Annotated[str, typer.Argument(help="M1, M2, M3 ou M4.")] = "M1",
    color: Annotated[str, typer.Option(help="Couleur de l'ABS.")] = "gris clair",
    fine: Annotated[bool, typer.Option("--fine", help="Série au centième de mm.")] = False,
) -> None:
    """Prépare une plaque à noter : éprouvettes, plateau, découpe. N'imprime rien."""
    _missing_cad()
    from brick_factory.calibration import assist
    from brick_factory.errors import BrickFactoryError
    from brick_factory.fabrication import build as fabrication
    from brick_factory.project.store import Store

    store = Store(get_settings())
    try:
        version = assist.start(store, model, color, fine=fine)
        typer.echo("Préparation des éprouvettes et découpe (quelques minutes)…")
        state = fabrication.status(store, version, wait_s=3600)
    except BrickFactoryError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    if state["status"] != "ready":
        typer.echo(state.get("error", state["status"]), err=True)
        raise typer.Exit(1)
    typer.echo(f"{version.project_id}, version {version.number} : {state['plates_count']} plateau")
    typer.echo("Suite : page « Calibration » de l'app.")


@calibration_app.command("prepare", hidden=True)
def calibration_prepare(project: str, version: int) -> None:
    """Travail lancé par ``calibration start``, l'app ou Claude."""
    from brick_factory.calibration import assist
    from brick_factory.errors import BrickFactoryError
    from brick_factory.fabrication import build as fabrication
    from brick_factory.project.store import Store

    store = Store(get_settings())
    target = store.version(project, version)

    def progress(stage: str, done: int, total: int) -> None:
        fabrication.track(store, target, pid=os.getpid(), stage=stage, done=done, total=total)

    try:
        assist.prepare(store, target, progress)
        fabrication.slice_all(store, target, None, progress)
    except (BrickFactoryError, ValueError) as error:
        fabrication.track(store, target, error=str(error))
        raise typer.Exit(1) from error
    fabrication.track(store, target, finished=True)


@printer_app.command("queue")
def printer_queue(
    project: Annotated[
        str | None, typer.Argument(help="Projet dont ajouter les plateaux restants.")
    ] = None,
    plate: Annotated[
        list[int] | None, typer.Option(help="Seulement ce plateau (répétable).")
    ] = None,
) -> None:
    """Montre la file d'impression, ou y ajoute un projet. Ne lance rien."""
    from brick_factory.errors import BrickFactoryError
    from brick_factory.fabrication.build import duration
    from brick_factory.project.queue import PrintQueue, overview
    from brick_factory.project.store import Store

    store = Store(get_settings())
    try:
        if project is not None:
            typer.echo(f"{PrintQueue(store).add(project, None, plate or ())} plateau(x) ajouté(s)")
        state = overview(store)
    except BrickFactoryError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    told = {
        "printing": "en cours",
        "ready": "validé, prêt à lancer",
        "to_approve": "à valider dans l'app",
        "unsliced": "à découper",
        "changed": "refait depuis : à retirer de la file",
    }
    for line in state["queue"]:
        time = duration(line["seconds"]) if line["seconds"] else "durée inconnue"
        typer.echo(
            f"  {line['name']}, plateau {line['plate']} ({line['color']}) : {time}, "
            f"{told[line['state']]}"
        )
    for line in state["filament"]:
        if line["missing_queue"]:
            typer.echo(f"  ! ABS {line['color']} : il manque {line['missing_queue']} g")
    for one in state["projects"]:
        if one["left"]:
            typer.echo(f"  {one['name']} : {one['done']} plateaux sur {one['plates']} imprimés")


if __name__ == "__main__":  # pragma: no cover
    app()
