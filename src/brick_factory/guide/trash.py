"""Corbeille : supprimer un projet sans regret, le rétablir, ou l'effacer pour de bon.

Seul Alexandre supprime, d'un clic dans l'app : aucun outil MCP n'appelle ce module.
Un projet mis à la corbeille perd ses validations et sa place dans la file d'impression ;
rétabli, il faut valider de nouveau ses plateaux.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from brick_factory.calibration import assist
from brick_factory.errors import BrickFactoryError
from brick_factory.fabrication import build as fabrication
from brick_factory.guide import journey as journeys
from brick_factory.instructions import build as notices
from brick_factory.project.prints import PrintDesk
from brick_factory.project.queue import PrintQueue
from brick_factory.project.store import Project, Store


def discard(store: Store, project: str) -> Project:
    """Met un projet à la corbeille, sauf s'il sert en ce moment."""
    found = store.project(project)
    _check_idle(store, found)
    PrintQueue(store).withdraw(found.id)
    store.trash(found.id)
    if store.view().get("project") == found.id:
        store.set_view("empty")
    return found


def _check_idle(store: Store, project: Project) -> None:
    if PrintDesk(store).is_printing(project.id):
        raise BrickFactoryError("ce projet est en cours d'impression : attendre la fin")
    if any(
        j.project == project.id and journeys.is_running(store.settings, j.id)
        for j in journeys.listing(store.settings)
    ) or any(
        work.status(store, version)["status"] == "running"
        for version in store.versions(project.id)
        for work in (notices, fabrication)
    ):
        raise BrickFactoryError("ce projet est en préparation : attendre la fin")
    active = store.active_calibration()
    if active and any(
        version.project_id == project.id and run.profile == active
        for version, run in assist.runs(store)
    ):
        raise BrickFactoryError(
            "ses réglages sont en service : revenir d'abord aux réglages de départ, "
            "page Calibration"
        )


def listing(store: Store) -> list[dict[str, Any]]:
    return [asdict(project) for project in store.trashed()]


def erase(store: Store, project: str) -> None:
    """Efface pour de bon un projet de la corbeille, avec ses parcours."""
    store.erase(project)
    for journey in journeys.listing(store.settings):
        if journey.project == project:
            journeys.forget(store.settings, journey.id)


def empty(store: Store) -> int:
    """Vide la corbeille. Renvoie le nombre de projets effacés."""
    projects = store.trashed()
    for project in projects:
        erase(store, project.id)
    return len(projects)
