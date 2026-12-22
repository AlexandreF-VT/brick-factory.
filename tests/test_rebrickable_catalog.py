from dataclasses import replace
from pathlib import Path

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


def test_broken_links_do_not_block_the_catalog(tmp_path: Path) -> None:
    # Le 22/12/2026, un seul lien vers une pièce supprimée faisait échouer tout l'import.
    from rebrickable.errors import DatasetIntegrityError

    links = [("B", "disparue", "3001"), ("B", "3001", "disparue")]
    with pytest.raises(DatasetIntegrityError):
        build_catalog(tmp_path / "strict", links)
    with tolerate_broken_links():
        catalog = build_catalog(tmp_path / "tolerant", links)
    assert catalog.get_set("9001").name == "Camion d'essai"
    assert "9301" in catalog.alternates(["9300"])["9300"]  # les bons liens restent
    with pytest.raises(DatasetIntegrityError):
        build_catalog(tmp_path / "apres", links)
