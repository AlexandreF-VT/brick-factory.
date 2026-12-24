"""Parties d'un set importé (vaisseau, aile gauche, figurine…), et projet à part pour l'une d'elles.

Le fichier d'origine d'un set (``source.mpd``) est divisé en sous-modèles par son auteur. En
extraire un donne un fichier LDraw complet, relu comme n'importe quel set : la notice y
retrouve donc les sous-ensembles et les étapes de l'auteur.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field

from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.parts.colors import resolve_color
from brick_factory.project.model import BrickModel
from brick_factory.project.store import Store, Version, slugify
from brick_factory.sources.ldraw_geometry import LDrawLibrary
from brick_factory.sources.ldraw_model import _Reader, read_model
from brick_factory.sources.ldraw_text import references, split_sections
from brick_factory.sources.set_import import SOURCE_FILE, load_check, save_version

#: En dessous, ce n'est pas une partie qu'on voudrait imprimer seule.
_MIN_PIECES = 3
_SET_PREFIX = re.compile(r"^\d{3,}(?:-\d+)?\s*-\s*(?=\S)")
_INHERITED = "16"
_LONGEST_ID = 60
"""Longueur où ``slugify`` coupe."""
_LONGEST_PART = 36


@dataclass
class Section:
    """Sous-modèle du set, tel que son auteur l'a découpé."""

    number: int
    name: str
    key: str
    """Nom du bloc ``0 FILE``."""
    color: str
    """Couleur LDraw reçue du modèle qui le pose."""
    pieces: int
    copies: int
    colors: list[str]
    """Couleurs principales, les plus fréquentes d'abord."""
    inside: int | None
    """Numéro de la partie qui la contient."""


@dataclass
class SetSections:
    project: str
    version: int
    source: str
    sections: list[Section]
    warnings: list[str] = field(default_factory=list)


@dataclass
class SetPart:
    version: Version
    model: BrickModel
    section: Section
    warnings: list[str]


def list_sections(
    store: Store, library: LDrawLibrary, project: str, version: int | None = None
) -> SetSections:
    """Parties du set, dans l'ordre du modèle ; liste vide s'il n'est pas divisé."""
    target = store.version(project, version)
    earlier = [v for v in store.versions(target.project_id) if v.number <= target.number]
    for origin in reversed(earlier):
        source = store.load_files(origin, [SOURCE_FILE]).get(SOURCE_FILE)
        if source is not None:
            break
    else:
        raise NotFoundError(f"{target.project_id} n'est pas un set importé : pas de parties")
    check = load_check(store, origin)
    if check is not None and check.layout == "parts":
        raise BrickFactoryError(
            "ce projet est une planche de pièces, sans modèle 3D : elle n'a pas de parties. "
            "Donner un fichier .io, .ldr ou .mpd à set_import, ou choisir par couleur"
        )
    warnings = []
    if origin.number != target.number:
        warnings.append(
            f"parties lues dans la version {origin.number}, telle qu'importée : "
            "les modifications faites ensuite n'y sont pas"
        )
    return SetSections(
        target.project_id, origin.number, source, read_sections(source, library), warnings
    )


def read_sections(source: str, library: LDrawLibrary) -> list[Section]:
    reader = _Reader(source, library)
    # Lit tout une fois : un fichier qui se contient lui-même est refusé ici.
    _colors(reader, reader.root, _INHERITED, library)
    names = _names(reader)
    copies: Counter[str] = Counter()
    first: dict[str, tuple[str, str]] = {}
    for key, color, parent in _walk(reader, reader.root, _INHERITED):
        copies[key] += 1
        first.setdefault(key, (color, parent))

    found: dict[str, Section] = {}
    for key, (color, parent) in first.items():
        colors = _colors(reader, key, color, library)
        if colors.total() < _MIN_PIECES:
            continue
        found[key] = Section(
            number=len(found) + 1,
            name=names[key],
            key=key,
            color=color,
            pieces=colors.total(),
            copies=copies[key],
            colors=[name for name, _ in colors.most_common(3)],
            inside=found[parent].number if parent in found else None,
        )
    return list(found.values())


def find_section(sections: list[Section], query: str) -> Section:
    """Partie désignée par son numéro dans la liste, ou par son nom."""
    if not sections:
        raise NotFoundError(
            "le modèle 3D de ce set n'est pas divisé en parties : choisir par étapes ou par "
            "couleur, avec model_edit"
        )
    asked = query.strip()
    wanted = slugify(asked)
    exact = [s for s in sections if slugify(s.name) == wanted or str(s.number) == asked]
    close = exact or [s for s in sections if wanted in slugify(s.name)]
    if len(close) == 1:
        return close[0]
    shown = ", ".join(f"{s.number} {s.name}" for s in (close or sections)[:20])
    problem = "plusieurs parties correspondent à" if close else "aucune partie ne s'appelle"
    raise NotFoundError(f"{problem} « {asked} ». Parties : {shown}")


def extract(source: str, section: Section) -> str:
    """Fichier LDraw de cette seule partie, avec tout ce qu'elle contient."""
    blocks = split_sections(source)
    kept = [section.key]
    for key in kept:  # la liste s'allonge pendant le parcours
        kept += [r for r in dict.fromkeys(references(blocks[key])) if r in blocks and r not in kept]
    lines = []
    for key in kept:
        body = blocks[key]
        if key == section.key:
            body = "\n".join(_painted(line, section.color) for line in body.splitlines())
        lines += [f"0 FILE {key}", body.strip("\n")]
    return "\n".join(lines) + "\n"


def make_part(
    store: Store, library: LDrawLibrary, project: str, query: str, version: int | None = None
) -> SetPart:
    """Crée le projet d'une partie du set. Le projet du set entier ne change pas."""
    listed = list_sections(store, library, project, version)
    section = find_section(listed.sections, query)
    text = extract(listed.source, section)
    title = _title(store.project(listed.project).name, section)
    result = read_model(text, title, library)
    warnings = [*listed.warnings, *result.warnings]
    if section.copies > 1:
        warnings.append(f"présente {section.copies} fois dans le set : le projet en contient une")
    # Cette note ne commence pas par « Importé ( » : set_version prendrait la partie pour le set.
    note = f"Partie « {section.name} » de {listed.project}, version {listed.version}"
    done = save_version(store, title, result.model, library, note, text, None)
    return SetPart(done, result.model, section, warnings)


def _title(whole: str, section: Section) -> str:
    """Nom du projet. Un identifiant est coupé à 60 lettres : la partie doit y rester lisible,
    sinon deux parties d'un set au nom long iraient dans le même projet."""
    part = section.name
    if len(slugify(part)) > _LONGEST_PART:
        part = f"{part[:_LONGEST_PART].strip()} {section.number}"
    words = whole.split()
    while len(words) > 1 and len(slugify(" ".join(words))) + len(slugify(part)) + 1 >= _LONGEST_ID:
        words.pop()
    return f"{' '.join(words)} ({part})"


def _painted(line: str, color: str) -> str:
    fields = line.split(maxsplit=2)
    if len(fields) == 3 and fields[0] == "1" and fields[1] == _INHERITED:
        return f"1 {color} {fields[2]}"
    return line


def _walk(reader: _Reader, name: str, color: str) -> Iterator[tuple[str, str, str]]:
    """(partie, couleur reçue, partie qui la pose) à chaque pose d'un sous-modèle."""
    for group in reader._steps(reader.sections[name]):
        for ref, own, _ in group:
            if ref in reader.sections and ref not in reader.leaves:
                shade = color if own == _INHERITED else own
                yield ref, shade, name
                yield from _walk(reader, ref, shade)


def _colors(reader: _Reader, name: str, color: str, library: LDrawLibrary) -> Counter[str]:
    """Nombre de pièces par couleur, sous-modèles compris."""
    import numpy as np

    codes = Counter(shade for _, shade, _, _ in reader.pieces(name, np.eye(4), color))
    named: Counter[str] = Counter()
    for code, count in codes.items():
        try:
            named[resolve_color(code, library.root).name] += count
        except NotFoundError:
            named[f"couleur {code}"] += count
    return named


def _names(reader: _Reader) -> dict[str, str]:
    """Nom lisible de chaque bloc : son titre, ou son nom de fichier si le titre sert deux fois."""
    titles = {}
    for key, body in reader.sections.items():
        first = next((line.strip() for line in body.splitlines() if line.strip()), "")
        title = first[1:].strip() if first.startswith("0 ") else ""
        # « 0 Name: … », « 0 !LDRAW_ORG … » ou « 0 STEP » ne sont pas des titres.
        if re.match(r"!|//|(name|author):|step$|rotstep\b", title, re.IGNORECASE):
            title = ""
        titles[key] = _SET_PREFIX.sub("", title)
    uses = Counter(slugify(t) for t in titles.values() if t)
    names: dict[str, str] = {}
    taken: Counter[str] = Counter()
    for key, title in titles.items():
        if not title or uses[slugify(title)] > 1:
            title = _SET_PREFIX.sub("", key.rsplit("/", 1)[-1].rsplit(".", 1)[0])
        taken[slugify(title)] += 1
        repeat = taken[slugify(title)]
        names[key] = f"{title} ({repeat})" if repeat > 1 else title
    return names
