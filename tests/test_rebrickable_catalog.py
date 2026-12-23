from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx2
import pytest

pytest.importorskip("rebrickable")

from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.parts.colors import resolve_color
from brick_factory.sources.rebrickable_catalog import Catalog, tolerate_broken_links

from .catalog_fixture import build_catalog


@pytest.fixture(scope="module")
def catalog(tmp_path_factory: pytest.TempPathFactory) -> Catalog:
    return build_catalog(tmp_path_factory.mktemp("catalogue"))


def test_set_number_without_suffix(catalog: Catalog) -> None:
    found = catalog.get_set("9001")
    assert (found.number, found.name, found.year, found.theme) == (
        "9001-1",
        "Camion d'essai",
        1999,
        "Essais > Camions",
    )
    assert catalog.get_set("9001-2").year == 1980
    with pytest.raises(NotFoundError, match="1234-1"):
        catalog.get_set("1234")


def test_search(catalog: Catalog) -> None:
    assert [s.number for s in catalog.search("camion").sets] == ["9001-1", "9002-1"]
    assert [s.number for s in catalog.search("camion", max_parts=100).sets] == ["9001-1"]
    assert catalog.search("9001").sets[0].number == "9001-1"
    assert catalog.search("camion", limit=1).total == 2
    assert catalog.search("licorne").sets == []


def test_inventory_includes_minifigs_but_not_spares(catalog: Catalog) -> None:
    rows = {(r.part, r.color_id): r.quantity for r in catalog.inventory("9001-1")}
    assert rows == {("3001", 4): 2, ("3024", 7): 3, ("973pr01c01", 4): 1}
    with pytest.raises(NotFoundError, match="inventaire"):
        catalog.inventory("9002-1")


def test_colors_match_by_number_or_name(catalog: Catalog) -> None:
    colors = [resolve_color(c) for c in (4, 47, 73, 320)]
    # 73 : le numéro désigne autre chose chez Rebrickable, c'est le nom qui compte.
    assert catalog.color_ids(colors) == {4: 4, 47: 47, 73: 1050, 320: None}
    # LDraw distingue le caoutchouc, pas Rebrickable.
    rubber = replace(resolve_color(4), code=324, ldraw_name="Rubber_Red", value="#C40026")
    assert catalog.color_ids([rubber]) == {324: 4}


def test_alternate_molds(catalog: Catalog) -> None:
    assert catalog.alternates(["9301", "3001"]) == {"9301": {"9300"}, "3001": set()}


def test_missing_catalog_says_what_to_do(tmp_path: Path) -> None:
    from rebrickable.config import Config

    config = Config(database_path=tmp_path / "absent.sqlite", cache_path=tmp_path)
    with pytest.raises(BrickFactoryError, match="bf setup catalog"):
        Catalog(config).get_set("9001")


@pytest.mark.parametrize(
    "extra",
    [
        # Pannes réelles des 22 et 23/12/2026 : pièce supprimée, set neuf sans sa fiche.
        {"part_relationships": [("B", "disparue", "3001"), ("B", "3001", "disparue")]},
        {"inventories": [(9, 1, "67003-1")], "inventory_parts": [(9, "3001", 4, 1, "False", "")]},
        {
            "themes": [(8, "Orphelin", 99)],
            "parts": [("x", "Sans catégorie", 99, "Plastic")],
            "sets": [("9009-1", "Sans thème", 2026, 99, 1, "")],
            "elements": [("1", "x", 4, ""), ("2", "3001", 999, "")],
            "inventories": [(9, 1, "9009-1")],
            "inventory_parts": [(1, "x", 4, 1, "False", ""), (1, "3001", 999, 1, "False", "")],
            "inventory_sets": [(9, "9001-1", 1), (1, "9009-1", 1)],
            "inventory_minifigs": [(9, "fig-1", 1), (1, "fig-9", 1)],
        },
    ],
)
def test_broken_links_do_not_block_the_catalog(
    tmp_path: Path, extra: dict[str, list[tuple[Any, ...]]]
) -> None:
    from rebrickable.errors import DatasetIntegrityError

    with pytest.raises(DatasetIntegrityError):
        build_catalog(tmp_path / "strict", extra)
    with tolerate_broken_links():
        catalog = build_catalog(tmp_path / "tolerant", extra)
    assert catalog.get_set("9001").name == "Camion d'essai"
    assert "9301" in catalog.alternates(["9300"])["9300"]  # les bons liens restent
    with pytest.raises(DatasetIntegrityError):
        build_catalog(tmp_path / "apres", extra)


def test_a_damaged_catalog_is_still_refused(tmp_path: Path) -> None:
    from rebrickable.errors import DatasetIntegrityError

    lost = [(100 + n, 1, f"{n}-1") for n in range(11)]
    with tolerate_broken_links(), pytest.raises(DatasetIntegrityError):
        build_catalog(tmp_path, {"inventories": lost})


def _fake_api(monkeypatch: pytest.MonkeyPatch, response: httpx2.Response) -> list[httpx2.Request]:
    """Remplace le réseau de la bibliothèque rebrickable ; renvoie les demandes reçues."""
    seen: list[httpx2.Request] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return response

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(answer))
    monkeypatch.setattr("rebrickable.api.transport.httpx2.AsyncClient", lambda **_: client)
    return seen


def test_ldraw_numbers_from_the_api(catalog: Catalog, monkeypatch: pytest.MonkeyPatch) -> None:
    part = {"part_num": "9301", "name": "Rondelle", "external_ids": {"LDraw": ["9300A"]}}
    page = {"count": 1, "next": None, "previous": None, "results": [part]}
    seen = _fake_api(monkeypatch, httpx2.Response(200, json=page))
    assert catalog.ldraw_ids(["9301"], "cle") == {"9301": {"9300a"}}
    assert seen[0].url.params["part_nums"] == "9301"
    assert "cle" not in str(seen[0].url)


def test_refused_api_key_is_reported(catalog: Catalog, monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_api(monkeypatch, httpx2.Response(401, json={"detail": "Invalid API key."}))
    with pytest.raises(BrickFactoryError, match="API Rebrickable"):
        catalog.ldraw_ids(["9301"], "cle")


def test_closest_shade_wins_between_same_number_and_same_name(catalog: Catalog) -> None:
    # Numéro 14 pour les deux catalogues, mais la teinte est celle du « Red » de Rebrickable.
    red = replace(resolve_color(4), code=14, ldraw_name="Red")
    assert catalog.color_ids([red]) == {14: 4}
    yellow = replace(resolve_color(14), ldraw_name="Red")
    assert catalog.color_ids([yellow]) == {14: 14}


def test_every_official_color_gets_an_ldraw_code(catalog: Catalog) -> None:
    codes = catalog.ldraw_codes([resolve_color(c) for c in (0, 4, 47, 73)])
    assert {k: codes[k] for k in (0, 4, 47, 1050)} == {0: 0, 4: 4, 47: 47, 1050: 73}
    assert codes[14] in {4, 73}  # jaune absent de LDraw ici : teinte la plus proche
    assert -1 not in codes
