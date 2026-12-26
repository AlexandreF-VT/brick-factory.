"""Étiquettes des projets : des mots libres, pour les ranger et les retrouver."""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable

from brick_factory.errors import BrickFactoryError
from brick_factory.project.store import Store

MAX_LENGTH = 34
MAX_TAGS = 13

_SCHEMA = """
CREATE TABLE IF NOT EXISTS project_tags (
    project_id TEXT NOT NULL,
    tag TEXT NOT NULL,
    PRIMARY KEY (project_id, tag)
);
"""


def alphabetical(tag: str) -> str:
    """Clé de tri sans accents ni majuscules : « été » avant « Vaisseau »."""
    plain = unicodedata.normalize("NFD", tag.casefold())
    return "".join(c for c in plain if not unicodedata.combining(c))


def all_tags(store: Store) -> dict[str, list[str]]:
    """Étiquettes de chaque projet, par ordre alphabétique."""
    result: dict[str, list[str]] = {}
    with store._db() as db:
        db.executescript(_SCHEMA)
        for row in db.execute("SELECT project_id, tag FROM project_tags"):
            result.setdefault(row["project_id"], []).append(row["tag"])
    return {project: sorted(tags, key=alphabetical) for project, tags in result.items()}


def set_tags(store: Store, project: str, wanted: Iterable[str]) -> list[str]:
    """Remplace les étiquettes d'un projet.

    « vaisseau » reprend l'écriture d'un « Vaisseau » déjà employé : une seule étiquette.
    """
    found = store.project(project)
    visible = {p.id for p in store.projects()} - {found.id}
    known = {
        tag.casefold(): tag
        for owner, tags in all_tags(store).items()
        if owner in visible
        for tag in tags
    }
    chosen: dict[str, str] = {}
    for text in wanted:
        tag = " ".join(text.split()).lstrip("#").strip()
        if len(tag) > MAX_LENGTH:
            raise BrickFactoryError(f"étiquette trop longue ({MAX_LENGTH} caractères au plus)")
        if tag:
            chosen.setdefault(tag.casefold(), known.get(tag.casefold(), tag))
    if len(chosen) > MAX_TAGS:
        raise BrickFactoryError(f"trop d'étiquettes ({MAX_TAGS} au plus par projet)")
    with store._db() as db:
        db.execute("DELETE FROM project_tags WHERE project_id = ?", (found.id,))
        db.executemany(
            "INSERT INTO project_tags VALUES (?, ?)", [(found.id, tag) for tag in chosen.values()]
        )
        store._log(db, "tags_set", project=found.id, tags=list(chosen.values()))
    return sorted(chosen.values(), key=alphabetical)


def change_tags(
    store: Store, project: str, add: Iterable[str] = (), remove: Iterable[str] = ()
) -> list[str]:
    """Ajoute et retire des étiquettes sans toucher aux autres."""
    found = store.project(project)
    gone = {" ".join(tag.split()).lstrip("#").strip().casefold() for tag in remove}
    kept = [tag for tag in all_tags(store).get(found.id, []) if tag.casefold() not in gone]
    return set_tags(store, found.id, [*kept, *add])
