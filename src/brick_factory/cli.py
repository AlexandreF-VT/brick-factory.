"""Ligne de commande ``bf`` (alias ``brick-factory``)."""

from __future__ import annotations

import json
from typing import Annotated

import typer

from brick_factory import __version__, doctor
from brick_factory.config import get_settings
from brick_factory.parts.nominal import NOMINAL
from brick_factory.sources import setup as data_setup

app = typer.Typer(
    help="Brick Factory : briques compatibles LEGO imprimées en 3D et notices de montage.",
    no_args_is_help=True,
    add_completion=False,
)
setup_app = typer.Typer(help="Télécharger les données externes (LDraw, Rebrickable).")
serve_app = typer.Typer(help="Lancer les serveurs locaux (MCP, API + visionneuse).")
app.add_typer(setup_app, name="setup")
app.add_typer(serve_app, name="serve")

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
    if strict and any(c.status is doctor.Status.MISSING for c in checks):
        raise typer.Exit(1)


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
    try:
        command = data_setup.rebrickable_refresh_command(force)
    except data_setup.MissingDependencyError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(2) from error
    raise typer.Exit(data_setup.run(command, env=data_setup.rebrickable_env()))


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
        create_app(settings), host=host or settings.api_host, port=port or settings.api_port
    )


if __name__ == "__main__":  # pragma: no cover
    app()
