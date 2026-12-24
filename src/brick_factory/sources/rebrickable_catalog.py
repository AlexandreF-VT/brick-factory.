"""Catalogue Rebrickable hors ligne : recherche de sets, inventaires, correspondances.

Enveloppe synchrone autour de la bibliothèque ``rebrickable`` (asynchrone). Tout se
lit dans le catalogue téléchargé par ``bf setup catalog``. La clé API ne sert qu'à
:meth:`Catalog.ldraw_ids`, pour les pièces que le catalogue ne sait pas relier à LDraw.
"""

from __future__ import annotations

import asyncio
import math
import re
import sqlite3
from collections.abc import Awaitable, Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.parts.colors import Color
from brick_factory.sources.inventory import ANY_COLOR, InventoryRow

if TYPE_CHECKING:
    from rebrickable import RebrickableSession
    from rebrickable.config import Config

#: Le numéro lui-même peut contenir un tiret : M20-2552-10.
_SET_NUMBER = re.compile(r"[\w.]+(?:-[\w.]+)*?(-\d+)?")
#: Deux teintes plus éloignées que cela (sur 441) ne sont pas la même couleur.
_SAME_COLOR = 110.0


@dataclass(frozen=True, slots=True)
class SetInfo:
    number: str
    name: str
    year: int
    theme: str
    parts: int
    """Nombre de pièces annoncé par Rebrickable."""
    image: str = ""
    """Adresse de la photo du set, vide si Rebrickable n'en a pas."""

    @property
    def url(self) -> str:
        return f"https://rebrickable.com/sets/{self.number}/"


@dataclass(frozen=True, slots=True)
class Item:
    """Un élément d'un set : boîte, figurine ou pièce."""

    quantity: int
    image: str
    """Adresse de sa photo, vide si Rebrickable n'en a pas."""


@dataclass(frozen=True, slots=True)
class SetSearch:
    sets: list[SetInfo]
    total: int


def set_number(query: str) -> str:
    """Numéro complet d'un set : ``889`` devient ``889-1``."""
    text = query.strip()
    match = _SET_NUMBER.fullmatch(text)
    if match is None:
        raise BrickFactoryError(f"numéro de set invalide : {query} (attendu : 889-1 ou 889)")
    return text if match[1] else f"{text}-1"


def box_number(number: str) -> str:
    """Numéro écrit sur la boîte : ``889-1`` donne ``889``."""
    return re.sub(r"-\d+$", "", number)


def _run[T](work: Callable[[], Awaitable[T]]) -> T:
    """Exécute du code asynchrone, même appelé depuis une boucle déjà en marche (MCP)."""

    async def main() -> T:
        return await work()

    with ThreadPoolExecutor(1) as pool:
        return pool.submit(lambda: asyncio.run(main())).result()


#: Lignes dont la référence n'existe pas, par table, dans l'ordre où les écarter :
#: retirer un set retire ensuite son inventaire, puis les pièces de cet inventaire.
_BROKEN: tuple[tuple[str, str], ...] = (
    ("parts", "part_cat_id NOT IN (SELECT id FROM part_categories)"),
    ("sets", "theme_id NOT IN (SELECT id FROM themes)"),
    (
        "part_relationships",
        "child_part_num NOT IN (SELECT part_num FROM parts)"
        " OR parent_part_num NOT IN (SELECT part_num FROM parts)",
    ),
    (
        "elements",
        "part_num NOT IN (SELECT part_num FROM parts)"
        " OR (color_id >= 0 AND color_id NOT IN (SELECT id FROM colors))",
    ),
    (
        "inventories",
        "owner_num NOT IN (SELECT set_num FROM sets)"
        " AND owner_num NOT IN (SELECT fig_num FROM minifigs)",
    ),
    (
        "inventory_parts",
        "inventory_id NOT IN (SELECT id FROM inventories)"
        " OR part_num NOT IN (SELECT part_num FROM parts)"
        " OR (color_id >= 0 AND color_id NOT IN (SELECT id FROM colors))",
    ),
    (
        "inventory_sets",
        "inventory_id NOT IN (SELECT id FROM inventories)"
        " OR set_num NOT IN (SELECT set_num FROM sets)",
    ),
    (
        "inventory_minifigs",
        "inventory_id NOT IN (SELECT id FROM inventories)"
        " OR fig_num NOT IN (SELECT fig_num FROM minifigs)",
    ),
)
#: Au-delà de cette part d'une table (et de 10 lignes), le fichier est abîmé, pas décalé.
_BROKEN_SHARE = 0.01


@contextmanager
def tolerate_broken_links() -> Iterator[None]:
    """Écarte, pendant l'import du catalogue, les lignes qui citent une fiche absente.

    Les fichiers de Rebrickable ne sont pas tous publiés au même instant : un set tout
    neuf peut avoir son inventaire avant sa fiche. ``rebrickable`` 1.1 refuse alors tout
    le catalogue. Un fichier où trop de lignes sont en cause reste refusé.
    """
    from rebrickable.catalog import importers

    validate = importers.validate_references

    def clean_then_validate(connection: sqlite3.Connection) -> None:
        connection.execute(
            "UPDATE themes SET parent_id = NULL"
            " WHERE parent_id IS NOT NULL AND parent_id NOT IN (SELECT id FROM themes)"
        )
        for table, broken in _BROKEN:
            total = connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            count = connection.execute(f"SELECT count(*) FROM {table} WHERE {broken}").fetchone()[0]
            if 0 < count <= max(10, total * _BROKEN_SHARE):
                connection.execute(f"DELETE FROM {table} WHERE {broken}")
        validate(connection)

    importers.validate_references = clean_then_validate
    try:
        yield
    finally:
        importers.validate_references = validate


def refresh(force: bool = False) -> int:
    """Télécharge le catalogue (commande ``rebrickable refresh``), renvoie son code de retour."""
    try:
        from rebrickable.cli import main
    except ImportError as error:
        raise BrickFactoryError(
            "bibliothèque rebrickable absente : uv sync --all-extras"
        ) from error
    with tolerate_broken_links():
        return main(["refresh", "--force"] if force else ["refresh"])


class Catalog:
    def __init__(self, config: Config | None = None) -> None:
        try:
            from rebrickable.config import Config
        except ImportError as error:
            raise BrickFactoryError(
                "bibliothèque rebrickable absente : uv sync --all-extras"
            ) from error
        self.config = config or Config.load()

    def _query[T](self, work: Callable[[RebrickableSession], Awaitable[T]]) -> T:
        from rebrickable import RebrickableSession
        from rebrickable.errors import CatalogUnavailableError

        async def session_work() -> T:
            async with await RebrickableSession.open(self.config) as session:
                return await work(session)

        try:
            return _run(session_work)
        except CatalogUnavailableError as error:
            raise BrickFactoryError(
                f"catalogue Rebrickable indisponible ({error}) : lancer uv run bf setup catalog"
            ) from error

    # --- Sets --------------------------------------------------------------

    def snapshot(self) -> tuple[Path, datetime]:
        """Fichier du catalogue en service, et sa date de téléchargement."""
        from rebrickable.catalog.database import catalog_state

        state = _run(lambda: catalog_state(self.config))
        if state.database_path is None or state.retrieved_at is None:
            raise BrickFactoryError(
                "catalogue Rebrickable indisponible : lancer uv run bf setup catalog"
            )
        return state.database_path, state.retrieved_at

    def all_sets(self) -> list[SetInfo]:
        """Tous les sets du catalogue, le plus récent d'abord."""
        path, _ = self.snapshot()
        with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as db:
            themes = {i: (name, up) for i, name, up in db.execute("SELECT * FROM themes")}
            rows = db.execute(
                "SELECT set_num, name, year, theme_id, num_parts, COALESCE(image_url, '')"
                " FROM sets ORDER BY year DESC, set_num"
            ).fetchall()

        def lineage(theme: int | None) -> str:
            names: list[str] = []
            while theme in themes and len(names) < 10:
                name, theme = themes[theme]
                names.insert(0, name)
            return " > ".join(names)

        paths = {theme: lineage(theme) for theme in themes}
        return [
            SetInfo(number, name, year, paths.get(theme, ""), parts, image)
            for number, name, year, theme, parts, image in rows
        ]

    def contents(self, number: str) -> list[Item]:
        """Contenu d'un set : ses boîtes, ses figurines, puis ses pièces, sans les rechanges.

        Une boîte ou une figurine sans photo est remplacée par ce qu'elle contient.
        """
        path, _ = self.snapshot()
        with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as db:
            return _contents(db, number, 1, 0)

    def get_set(self, query: str) -> SetInfo:
        number = set_number(query)

        async def work(session: RebrickableSession) -> SetInfo | None:
            found = await session.sets.get(number)
            return None if found is None else await _info(session, found)

        info = self._query(work)
        if info is None:
            raise NotFoundError(f"set inconnu de Rebrickable : {number}")
        return info

    def search(
        self,
        query: str,
        *,
        min_parts: int | None = None,
        max_parts: int | None = None,
        year_from: int | None = None,
        year_to: int | None = None,
        limit: int = 10,
    ) -> SetSearch:
        from rebrickable.types import SearchFilters, SearchKind

        filters = SearchFilters(
            min_parts=min_parts, max_parts=max_parts, year_from=year_from, year_to=year_to
        )

        async def work(session: RebrickableSession) -> SetSearch:
            result = await session.search(
                query, kinds={SearchKind.SET}, filters=filters, limit=limit
            )
            found = [await session.sets.require(hit.canonical_id) for hit in result.hits]
            return SetSearch([await _info(session, s) for s in found], result.total)

        return self._query(work)

    def inventory(self, query: str) -> list[InventoryRow]:
        """Inventaire officiel, figurines et sous-sets compris, sans les pièces de rechange."""
        from rebrickable.errors import InventoryNotFoundError

        number = set_number(query)

        async def work(session: RebrickableSession) -> list[InventoryRow]:
            bom = await session.sets.bill_of_materials(number)
            return [
                InventoryRow(r.part.part_num, r.color.id, r.quantity, r.part.name, r.color.name)
                for r in bom.rows
            ]

        try:
            return self._query(work)
        except InventoryNotFoundError as error:
            raise NotFoundError(f"pas d'inventaire Rebrickable pour le set {number}") from error

    # --- Correspondances ---------------------------------------------------

    def color_ids(self, colors: Iterable[Color]) -> dict[int, int | None]:
        """Numéro Rebrickable de chaque couleur LDraw, ``None`` si aucune ne correspond.

        Les numéros sont presque toujours les mêmes, avec des exceptions (57 : orange
        transparent pour LDraw, orange fluo pour Rebrickable). Entre la couleur de même
        numéro (si sa teinte est voisine) et celle de même nom, on prend la teinte la plus
        proche ; à défaut des deux, le rapprochement de la bibliothèque (teinte exacte).
        """
        from rebrickable.bridge.models import LDrawColorInfo

        wanted = list(colors)

        async def work(session: RebrickableSession) -> dict[int, int | None]:
            known = [c async for c in session.colors.iter()]
            by_id = {c.id: c for c in known}
            by_name: dict[tuple[str, bool], int] = {}
            for c in known:
                by_name.setdefault((_color_key(c.name), c.is_trans), c.id)
            result: dict[int, int | None] = {}
            for color in wanted:
                trans = color.alpha < 255
                same = by_id.get(color.code)
                name = _color_key(color.ldraw_name)
                found = []
                if same is not None and same.is_trans == trans and _near(same.rgb, color.value):
                    found.append(same)
                if (name, trans) in by_name:
                    found.append(by_id[by_name[name, trans]])
                if found:
                    result[color.code] = min(found, key=lambda c: _gap(c.rgb, color.value)).id
                else:
                    info = LDrawColorInfo(color.code, color.ldraw_name, color.value, color.alpha)
                    match = await session.ldraw.resolve_ldraw_color(info)
                    result[color.code] = match.target_identifier
            return result

        return self._query(work)

    def ldraw_codes(self, colors: Iterable[Color]) -> dict[int, int]:
        """Code LDraw de chaque couleur Rebrickable, au besoin la teinte la plus proche."""
        wanted = list(colors)
        ids = self.color_ids(wanted)
        solid = sorted((c for c in wanted if not c.ldraw_name.startswith("Rubber")), key=_code)
        result: dict[int, int] = {}
        for color in solid:
            found = ids[color.code]
            if found is not None and (found not in result or found == color.code):
                result[found] = color.code

        async def work(session: RebrickableSession) -> dict[int, tuple[str, bool]]:
            return {c.id: (c.rgb, c.is_trans) async for c in session.colors.iter()}

        for number, (value, trans) in self._query(work).items():
            close = [c for c in solid if (c.alpha < 255) == trans]
            if number not in result and number not in ANY_COLOR and close:
                result[number] = min(close, key=lambda c: _gap(c.value, value)).code
        return result

    def alternates(self, parts: Iterable[str]) -> dict[str, set[str]]:
        """Autres numéros de la même pièce (ancien moule, remplacement) selon Rebrickable."""
        from rebrickable.types import PartRef, PartSystem, RelationshipType

        wanted = list(parts)
        same = {RelationshipType.MOLD, RelationshipType.ALTERNATE}

        async def work(session: RebrickableSession) -> dict[str, set[str]]:
            result: dict[str, set[str]] = {}
            for part in wanted:
                found = await session.substitutes(
                    PartRef(PartSystem.REBRICKABLE, part), max_depth=1
                )
                result[part] = {s.candidate.value for s in found if s.relationship in same}
            return result

        return self._query(work)

    def ldraw_ids(self, parts: Iterable[str], api_key: str) -> dict[str, set[str]]:
        """Numéros LDraw donnés par l'API Rebrickable (une seule requête)."""
        from rebrickable import RebrickableClient
        from rebrickable.errors import RebrickableError

        wanted = sorted(set(parts))

        async def work() -> dict[str, set[str]]:
            async with RebrickableClient(api_key=api_key, config=self.config) as client:
                query: dict[str, Any] = {"part_nums": ",".join(wanted), "page_size": 1000}
                page = client.iter_parts(**query, inc_part_details=True)
                return {p.part_num: _ldraw_values(p.external_ids) async for p in page}

        try:
            return _run(work) if wanted else {}
        except RebrickableError as error:
            raise BrickFactoryError(f"API Rebrickable : {error}") from error


def _contents(db: sqlite3.Connection, owner: str, times: int, depth: int) -> list[Item]:
    found = db.execute(
        "SELECT id FROM inventories WHERE owner_num = ? ORDER BY version DESC LIMIT 1", (owner,)
    ).fetchone()
    if found is None or depth > 3:
        return []
    items: list[Item] = []
    for number, quantity, image in db.execute(
        "SELECT i.set_num, i.quantity, COALESCE(s.image_url, '') FROM inventory_sets i"
        " JOIN sets s USING (set_num) WHERE inventory_id = :id"
        " UNION ALL SELECT i.fig_num, i.quantity, COALESCE(m.image_url, '')"
        " FROM inventory_minifigs i JOIN minifigs m USING (fig_num) WHERE inventory_id = :id",
        {"id": found[0]},
    ).fetchall():
        inside = [] if image else _contents(db, number, times * quantity, depth + 1)
        items += inside or [Item(times * quantity, image)]
    parts = db.execute(
        "SELECT part_num, SUM(quantity), COALESCE(MAX(image_url), '') FROM inventory_parts"
        " WHERE inventory_id = ? AND NOT is_spare GROUP BY part_num, color_id",
        found,
    ).fetchall()
    return items + [Item(times * n, _own_photo(db, part, image)) for part, n, image in parts]


def _own_photo(db: sqlite3.Connection, part: str, image: str) -> str:
    """Rebrickable montre la pièce unie quand il n'a pas de photo de la pièce imprimée."""
    name = image.rpartition("/")[2].partition(".")[0]
    if "/elements/" in image:
        shown = db.execute("SELECT part_num FROM elements WHERE element_id = ?", (name,)).fetchone()
        name = shown[0] if shown else part
    return "" if name != part and name == re.sub(r"(pr|pat)\d+$", "", part) else image


async def _info(session: RebrickableSession, found: Any) -> SetInfo:
    lineage = [theme.name for theme in await session.themes.lineage(found.theme_id)]
    return SetInfo(found.set_num, found.name, found.year, " > ".join(lineage), found.num_parts)


def _color_key(name: str) -> str:
    text = re.sub(r"[\s_\-]+", " ", name.lower()).strip()
    return text.replace("grey", "gray").removeprefix("rubber ")


def _code(color: Color) -> int:
    return color.code


def _near(first: str, second: str) -> bool:
    return _gap(first, second) <= _SAME_COLOR


def _gap(first: str, second: str) -> float:
    """Distance entre deux teintes ``RRGGBB``."""

    def rgb(text: str) -> tuple[int, ...]:
        text = text.removeprefix("#")
        return tuple(int(text[i : i + 2], 16) for i in (0, 2, 4))

    return math.dist(rgb(first), rgb(second))


def _ldraw_values(external_ids: Any) -> set[str]:
    values: Any = next((v for k, v in dict(external_ids).items() if k.lower() == "ldraw"), [])
    if isinstance(values, dict):
        values = values.get("ext_ids", [])
    return {str(v).lower() for v in ([values] if isinstance(values, str | int) else values)}
