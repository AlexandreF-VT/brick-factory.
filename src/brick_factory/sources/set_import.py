"""Import d'un set existant (plan v3, mode A) : modèle LDraw, contrôle, nouvelle version."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.parts.colors import palette
from brick_factory.project.model import BrickModel
from brick_factory.project.store import Store, Version
from brick_factory.sources import omr
from brick_factory.sources.inventory import InventoryCheck, compare
from brick_factory.sources.ldraw_geometry import LDrawLibrary
from brick_factory.sources.ldraw_model import read_model
from brick_factory.sources.ldraw_text import split_sections
from brick_factory.sources.rebrickable_catalog import Catalog, SetInfo, set_number

SOURCE_FILE = "source.mpd"
INVENTORY_FILE = "inventory.json"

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
    """Importe un set par son numéro, depuis l'OMR ou depuis un fichier LDraw local."""
    number = set_number(query)
    warnings: list[str] = []
    catalog, info = None, None
    try:
        catalog = Catalog()
        info = catalog.get_set(number)
    except BrickFactoryError as error:
        warnings.append(f"inventaire non contrôlé : {error}")

    if file is not None:
        data, origin = _read(file), f"fichier {file.name}"
    else:
        found = omr.fetch(number, model_name, store.settings.cache_dir / "omr")
        data, origin = found.data, f"LDraw OMR, {found.name}"
    text = _decode(data)
    title = f"{number} {info.name if info else _title(text, number)}"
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


def _read(file: Path) -> bytes:
    path = file.expanduser()
    try:
        return path.read_bytes()
    except OSError as error:
        raise NotFoundError(f"fichier illisible : {path}") from error


def _decode(data: bytes) -> str:
    if data.startswith(b"PK"):
        raise BrickFactoryError(
            "fichier compressé (Studio .io ?) : l'exporter en LDraw (.ldr ou .mpd)"
        )
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")  # anciens fichiers de l'OMR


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
        alternates = catalog.alternates(left)
        key = store.settings.rebrickable_api_key
        if key is not None:
            try:
                for part, ids in catalog.ldraw_ids(left, key.get_secret_value()).items():
                    alternates.setdefault(part, set()).update(ids)
            except BrickFactoryError as error:
                warnings.append(f"rapprochement des numéros incomplet : {error}")
        check = compare(inventory, model, library, colors, alternates)
    check.set_number = number
    return check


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
