"""Import d'un set existant (plan v3, mode A) : modèle LDraw, contrôle, nouvelle version."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.parts.colors import palette
from brick_factory.project.model import BrickModel
from brick_factory.project.store import Store, Version, slugify
from brick_factory.sources import omr
from brick_factory.sources.inventory import InventoryCheck, compare, is_sticker
from brick_factory.sources.ldraw_geometry import LDrawLibrary
from brick_factory.sources.ldraw_model import read_model
from brick_factory.sources.ldraw_text import decode, split_sections
from brick_factory.sources.rebrickable_catalog import Catalog, SetInfo, set_number
from brick_factory.sources.set_parts import lay_out
from brick_factory.sources.studio import is_studio, studio_to_mpd

SOURCE_FILE = "source.mpd"
INVENTORY_FILE = "inventory.json"
_FROM_OMR = "Importé (LDraw OMR"

_AUTHOR = re.compile(r"^0\s+Author:\s*(\S.*?)\s*$", re.IGNORECASE | re.MULTILINE)


@dataclass
class SetImport:
    version: Version
    model: BrickModel
    info: SetInfo | None
    check: InventoryCheck | None
    """``None`` si le catalogue Rebrickable ou l'inventaire du set manque."""
    warnings: list[str] = field(default_factory=list)


def import_set(
    query: str,
    store: Store,
    library: LDrawLibrary,
    *,
    file: Path | None = None,
    model_name: str | None = None,
) -> SetImport:
    """Importe un set par son numéro, depuis l'OMR ou un fichier local (LDraw, Studio).

    Sans modèle 3D connu, crée la planche de ses pièces (``check.layout == "parts"``).
    """
    number = set_number(query)
    warnings: list[str] = []
    catalog, info = None, None
    try:
        catalog = Catalog()
        info = catalog.get_set(number)
    except BrickFactoryError as error:
        warnings.append(f"inventaire non contrôlé : {error}")

    try:
        if file is not None:
            data, origin = _read(file), f"fichier {file.name}"
        else:
            found = omr.fetch(number, model_name, store.settings.cache_dir / "omr")
            data, origin = found.data, f"LDraw OMR, {found.name}"
    except NotFoundError:
        if file is not None or model_name or catalog is None or info is None:
            raise
        return _import_parts(info, catalog, store, library)
    text = studio_to_mpd(data) if is_studio(data) else decode(data)
    title = _project_title(info) if info else f"{number} {_title(text, number)}"
    if model_name:
        title += f" ({model_name})"
    result = read_model(text, title, library)
    warnings += result.warnings

    check = None
    if model_name:
        warnings.append("modèle secondaire : l'inventaire du set n'est pas comparé")
    elif catalog is not None and info is not None:
        try:
            check = _check(number, catalog, result.model, library, store, warnings)
        except NotFoundError as error:
            warnings.append(f"inventaire non contrôlé : {error}")

    author = _AUTHOR.search(text)
    note = f"Importé ({origin})" + (f", modèle de {author[1]}" if author else "")
    version = _save(store, title, result.model, library, note, text, check)
    return SetImport(version, result.model, info, check, warnings)


def set_version(
    query: str, store: Store, library: LDrawLibrary, file: Path | None = None
) -> Version:
    """Dernière version du projet de ce set ; l'importe seulement s'il n'y est pas encore.

    Un set déjà importé puis modifié garde ainsi ses modifications.
    """
    prefix = f"{slugify(set_number(query))}-"
    for project in store.projects() if file is None else ():
        if not project.id.startswith(prefix):
            continue
        versions = store.versions(project.id)
        checks = [load_check(store, version) for version in versions]
        # Un modèle secondaire n'a pas de contrôle ; une planche n'est pas un modèle.
        if any(check is not None and check.layout == "model" for check in checks):
            if checks[-1] is not None and versions[-1].note.startswith(_FROM_OMR):
                break  # jamais modifié : relu, pour profiter des progrès de l'import
            return versions[-1]
    return import_set(query, store, library, file=file).version


def _import_parts(
    info: SetInfo, catalog: Catalog, store: Store, library: LDrawLibrary
) -> SetImport:
    """Sans modèle 3D : les pièces de l'inventaire, posées à plat."""
    warnings: list[str] = []
    inventory = catalog.inventory(info.number)
    absent = [r.part for r in inventory if not library.has(f"{r.part}.dat") and not is_sticker(r)]
    alternates = _alternates(absent, catalog, store, warnings)
    codes = catalog.ldraw_codes(palette(library.root).values())
    result = lay_out(_project_title(info), inventory, library, codes, alternates)
    warnings += result.warnings
    colors = catalog.color_ids(palette(library.root).values())
    for number, code in codes.items():  # couleurs posées dans la teinte la plus proche
        if colors.get(code) is None:
            colors[code] = number
    check = compare(inventory, result.model, library, colors, alternates)
    check.set_number, check.layout = info.number, "parts"
    note = "Planche de pièces, non assemblée : pas de modèle 3D dans l'OMR"
    source = result.model.to_ldraw(library)
    version = _save(store, result.model.title, result.model, library, note, source, check)
    return SetImport(version, result.model, info, check, warnings)


def instructions_url(number: str) -> str:
    """Page de la notice officielle (LEGO ne la propose pas pour tous les vieux sets)."""
    return f"https://www.lego.com/service/building-instructions/{number.partition('-')[0]}"


def _project_title(info: SetInfo) -> str:
    return f"{info.number} {info.name}"


def _read(file: Path) -> bytes:
    path = file.expanduser()
    try:
        return path.read_bytes()
    except OSError as error:
        raise NotFoundError(f"fichier illisible : {path}") from error


def _title(text: str, number: str) -> str:
    """Titre écrit dans le modèle, sans le numéro du set."""
    main = next(iter(split_sections(text).values()))
    first = next((line for line in main.splitlines() if line.strip()), "0")
    title = first.removeprefix("0").strip()
    return re.sub(rf"^{re.escape(number.partition('-')[0])}(-\d+)?\s*-?\s*", "", title) or "set"


def _check(
    number: str,
    catalog: Catalog,
    model: BrickModel,
    library: LDrawLibrary,
    store: Store,
    warnings: list[str],
) -> InventoryCheck:
    inventory = catalog.inventory(number)
    colors = catalog.color_ids(palette(library.root).values())
    check = compare(inventory, model, library, colors)
    if check.missing and check.extra:
        # Restent des pièces des deux côtés : demander leurs autres numéros.
        left = [d.part for d in check.missing]
        alternates = _alternates(left, catalog, store, warnings)
        check = compare(inventory, model, library, colors, alternates)
    check.set_number = number
    return check


def _alternates(
    parts: list[str], catalog: Catalog, store: Store, warnings: list[str]
) -> dict[str, set[str]]:
    """Autres numéros des pièces, complétés par l'API si la clé est configurée."""
    found = catalog.alternates(parts)
    key = store.settings.rebrickable_api_key
    if key is not None:
        try:
            for part, ids in catalog.ldraw_ids(parts, key.get_secret_value()).items():
                found.setdefault(part, set()).update(ids)
        except BrickFactoryError as error:
            warnings.append(f"rapprochement des numéros incomplet : {error}")
    return found


def _save(
    store: Store,
    title: str,
    model: BrickModel,
    library: LDrawLibrary,
    note: str,
    source: str,
    check: InventoryCheck | None,
) -> Version:
    files = {SOURCE_FILE: source}
    if check is not None:
        files[INVENTORY_FILE] = check.model_dump_json(indent=1)
    ldraw = model.to_ldraw(library)
    try:
        project = store.project(title)
    except NotFoundError:
        project = store.create_project(title)
    if project.latest:
        last = store.version(project.id)
        if store.load_ldraw(last) == ldraw and store.load_files(last, files) == files:
            return last
    return store.add_version(project.id, model, ldraw, note, files)


def load_check(store: Store, version: Version) -> InventoryCheck | None:
    """Contrôle d'inventaire d'une version importée, s'il existe."""
    text = store.load_files(version, [INVENTORY_FILE]).get(INVENTORY_FILE)
    return InventoryCheck.model_validate_json(text) if text else None
