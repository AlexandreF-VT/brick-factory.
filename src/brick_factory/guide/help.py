"""Dépannage : ce qui manque, ce que cela empêche, et quoi faire, sans jargon.

``doctor`` dit ce qui est installé ; ici on l'explique à Alexandre, et l'app répare d'un
clic ce qui peut l'être sans risque (:data:`REPAIRS`).
"""

from __future__ import annotations

import json
import shlex
import shutil
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any

from brick_factory import __version__, doctor
from brick_factory.config import REPO_ROOT, Settings
from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.jobs import is_locked, last_line, launch
from brick_factory.mcp_server import connect
from brick_factory.project import backup
from brick_factory.project.store import Store

_LOW_DISK_GB = 5
_OLD_BACKUP = timedelta(days=14)

#: Réparations sans risque : elles téléchargent ou ajoutent, et n'effacent rien.
REPAIRS: dict[str, tuple[str, ...]] = {
    "ldraw": ("setup", "ldraw"),
    "catalog": ("setup", "catalog"),
    "backup": ("backup", "create"),
    "claude": ("connect",),
}


class State(StrEnum):
    BLOCKED = "blocked"
    """Une fonction de l'app ne marche pas."""
    ADVISED = "advised"
    """Tout marche, mais il vaut mieux s'en occuper."""
    OPTIONAL = "optional"
    OK = "ok"


@dataclass(frozen=True, slots=True)
class Topic:
    key: str
    title: str
    state: State
    effect: str
    """Ce que cela permet, ou ce que son absence empêche."""
    fix: str = ""
    repair: str | None = None
    """Clé de :data:`REPAIRS` : l'app peut s'en charger."""
    command: str = ""
    """Ligne à coller dans le Terminal."""
    link: str = ""


def _terminal(command: str) -> str:
    return f"cd {shlex.quote(str(REPO_ROOT))} && {command}"


def topics(settings: Settings, checks: Sequence[doctor.Check] | None = None) -> list[Topic]:
    """Tous les sujets, le plus gênant d'abord."""
    found = {c.name: c for c in (checks or doctor.run_checks(settings))}
    rows = [
        _engine(found),
        _ldraw(found),
        _catalog(found),
        _slicer(found),
        _claude(),
        _disk(settings),
        _backup(settings),
        _app(found),
        _key(found),
        _photos(found),
    ]
    order = list(State)
    return sorted((r for r in rows if r is not None), key=lambda r: order.index(r.state))


def _ok(check: doctor.Check) -> bool:
    return check.status is doctor.Status.OK


def _engine(found: dict[str, doctor.Check]) -> Topic:
    title = "Moteur de Brick Factory"
    names = ["Python", "Visionneuse", *(lib for lib, _, _ in doctor.PYTHON_LIBS)]
    missing = [n for n in names if not _ok(found[n])]
    if not missing:
        return Topic("engine", title, State.OK, "Toutes ses bibliothèques sont installées.")
    return Topic(
        "engine",
        title,
        State.BLOCKED,
        f"Il manque : {', '.join(missing)}. Certaines fonctions s'arrêteront en erreur.",
        "Coller cette ligne dans le Terminal, attendre la fin, puis rouvrir l'app.",
        command=_terminal(
            "uv sync --all-extras && cd viewer && npm ci && npm run build"
            if "Visionneuse" in missing
            else "uv sync --all-extras"
        ),
    )


def _ldraw(found: dict[str, doctor.Check]) -> Topic:
    title = "Bibliothèque de pièces LDraw"
    if _ok(found["Bibliothèque LDraw"]):
        return Topic("ldraw", title, State.OK, "Les formes de toutes les pièces LEGO sont là.")
    return Topic(
        "ldraw",
        title,
        State.BLOCKED,
        "Sans elle, pas d'import de set, pas de notice et pas de vignettes.",
        "La télécharger (environ 100 Mo, quelques minutes).",
        repair="ldraw",
        command=_terminal("uv run bf setup ldraw"),
    )


def _catalog(found: dict[str, doctor.Check]) -> Topic:
    title = "Catalogue des sets"
    if _ok(found["Catalogue Rebrickable"]):
        return Topic("catalog", title, State.OK, "La recherche de sets marche hors ligne.")
    return Topic(
        "catalog",
        title,
        State.BLOCKED,
        "Sans lui, on ne peut pas chercher un set par son nom ni contrôler ses pièces.",
        "Le télécharger depuis Rebrickable (gratuit, quelques minutes).",
        repair="catalog",
        command=_terminal("uv run bf setup catalog"),
    )


def _slicer(found: dict[str, doctor.Check]) -> Topic:
    title = "Bambu Studio"
    if _ok(found["Bambu Studio"]):
        return Topic("slicer", title, State.OK, "Il découpe les plateaux avant l'impression.")
    if _ok(found["OrcaSlicer"]):
        return Topic("slicer", title, State.OK, "Absent, mais OrcaSlicer découpe à sa place.")
    return Topic(
        "slicer",
        title,
        State.BLOCKED,
        "Sans lui, les plateaux sont préparés mais pas découpés : rien à imprimer.",
        "Le télécharger, le glisser dans Applications, l'ouvrir une fois, puis réessayer.",
        link="https://bambulab.com/en/download/studio",
    )


def _claude() -> Topic | None:
    config = connect.desktop_config_path()
    title = "Claude"
    if not config.parent.is_dir():
        return None  # Claude Desktop n'est pas sur cet ordinateur
    try:
        data = json.loads(config.read_text(encoding="utf-8"))
        command = data["mcpServers"][connect.SERVER_NAME]["command"]
        linked = Path(command) == connect.server_command()
    except (OSError, ValueError, KeyError, TypeError, BrickFactoryError):
        linked = False
    if linked:
        return Topic("claude", title, State.OK, "L'app Claude sait utiliser Brick Factory.")
    return Topic(
        "claude",
        title,
        State.ADVISED,
        "L'app Claude n'est pas branchée sur Brick Factory : elle ne peut rien construire ici.",
        "La brancher, puis quitter Claude complètement (Cmd+Q) et le rouvrir.",
        repair="claude",
        command=_terminal("uv run bf connect"),
    )


def _disk(settings: Settings) -> Topic:
    title = "Place sur le disque"
    settings.ensure_dirs()
    free = shutil.disk_usage(settings.projects_dir).free / 1e9
    if free >= _LOW_DISK_GB:
        return Topic("disk", title, State.OK, f"{free:.0f} Go libres.")
    return Topic(
        "disk",
        title,
        State.ADVISED,
        f"Il reste {free:.1f} Go : une grande notice ou une découpe peut échouer.",
        "Vider la corbeille ou déplacer de gros fichiers, puis vérifier de nouveau.",
    )


def _backup(settings: Settings) -> Topic:
    title = "Sauvegarde des projets"
    saved = backup.listing(settings)
    if not Store(settings).projects():
        return Topic("backup", title, State.OK, "Rien à sauvegarder pour l'instant.")
    if saved and datetime.now() - saved[0].created_at < _OLD_BACKUP:
        return Topic("backup", title, State.OK, f"La dernière date du {saved[0].created_at:%d/%m}.")
    effect = (
        f"La dernière date du {saved[0].created_at:%d/%m/%Y}."
        if saved
        else "Tes projets n'existent que sur ce Mac, sans copie."
    )
    return Topic(
        "backup",
        title,
        State.ADVISED,
        effect,
        "En faire une maintenant, dans le dossier « Sauvegardes Brick Factory ».",
        repair="backup",
        command=_terminal("uv run bf backup create"),
    )


def _app(found: dict[str, doctor.Check]) -> Topic | None:
    if sys.platform != "darwin":
        return None
    title = "App Mac"
    if _ok(found["App Brick Factory"]):
        return Topic("app", title, State.OK, "Installée dans le dossier Applications.")
    return Topic(
        "app",
        title,
        State.OPTIONAL,
        "Brick Factory s'ouvre dans le navigateur. L'app lui donne sa propre fenêtre.",
        "La construire (plusieurs minutes la première fois).",
        command=_terminal("uv run bf app install"),
    )


def _key(found: dict[str, doctor.Check]) -> Topic:
    title = "Clé Rebrickable"
    if _ok(found["Clé API Rebrickable"]):
        return Topic("key", title, State.OK, "Elle aide à reconnaître les pièces rares.")
    return Topic(
        "key",
        title,
        State.OPTIONAL,
        "Sans elle, quelques pièces rares d'un set peuvent ne pas être reconnues.",
        "Créer une clé gratuite, puis l'écrire dans le fichier .env, après REBRICKABLE_API_KEY=.",
        link="https://rebrickable.com/api/",
    )


def _photos(found: dict[str, doctor.Check]) -> Topic:
    title = "Jeton Hugging Face"
    if _ok(found["Jeton Hugging Face"]):
        return Topic("photos", title, State.OK, "Plus de photos transformées chaque jour.")
    return Topic(
        "photos",
        title,
        State.OPTIONAL,
        "Sans lui, le service gratuit accepte peu de photos par jour.",
        "Créer un jeton gratuit, puis l'écrire dans le fichier .env, après HF_TOKEN=.",
        link="https://huggingface.co/settings/tokens",
    )


# --- Réparer ----------------------------------------------------------------------------------


def _files(settings: Settings, repair: str) -> tuple[Path, Path]:
    if repair not in REPAIRS:
        raise NotFoundError(f"réparation inconnue : {repair}")
    folder = settings.data_dir / "depannage"
    return folder / f"{repair}.verrou", folder / f"{repair}.log"


def repair(settings: Settings, name: str) -> None:
    """Lance une réparation. Déjà en cours : la laisse finir."""
    lock, log = _files(settings, name)
    launch(REPAIRS[name], lock, log, settings)


def report(settings: Settings) -> dict[str, Any]:
    """Page Dépannage : sujets, réparations en cours, et texte à donner à Claude."""
    rows = []
    for topic in topics(settings):
        row = asdict(topic)
        if topic.repair:
            lock, log = _files(settings, topic.repair)
            running = is_locked(lock)
            row["running"] = running
            # Le sujet est encore là alors que la réparation est finie : elle a échoué.
            row["log"] = last_line(log)
        rows.append(row)
    return {
        "version": __version__,
        "topics": rows,
        "claude": _for_claude(rows),
    }


def _for_claude(rows: list[dict[str, Any]]) -> str:
    lines = [f"Aide-moi à réparer Brick Factory (version {__version__}). Voici son diagnostic :"]
    for row in rows:
        if row["state"] in (State.BLOCKED, State.ADVISED):
            lines.append(f"- {row['title']} : {row['effect']}")
            if row.get("log"):
                lines.append(f"  Dernier message : {row['log']}")
    if len(lines) == 1:
        lines.append("- rien d'anormal n'a été trouvé.")
    lines.append("Commence par system_status, et explique-moi quoi faire simplement.")
    return "\n".join(lines)
