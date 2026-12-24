"""Liste d'achat : grammes par couleur, bobines, filament conseillé et lien."""

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from brick_factory.api.app import create_app
from brick_factory.cli import app
from brick_factory.fabrication import build as fabrication
from brick_factory.fabrication import shopping
from brick_factory.fabrication.planning import FabricationPlan
from brick_factory.fabrication.shopping import Need
from brick_factory.parts.colors import palette
from brick_factory.project import queue as printing
from brick_factory.project.prints import PrintDesk, set_stock
from brick_factory.project.store import Store

from .test_prints import CODE, _approve, _finish, fast_code, plan, store

__all__ = ["fast_code", "plan", "store"]


def _need(code: int, grams: float) -> Need:
    color = palette()[code]
    return Need(color.name, code, color.value, grams)


def test_catalog_is_usable() -> None:
    catalog = shopping.load_catalog()
    shops = {shop.name for shop in catalog.shop}
    for product in catalog.product:
        assert product.shop in shops
        assert product.url.startswith("https://")
        assert product.shades
        for shade in product.shades:
            assert shade.match or shade.near
            assert not set(shade.match) & set(shade.near)
    # Les couleurs les plus courantes des sets ont toutes une teinte fidèle.
    for code in (0, 1, 4, 14, 15, 19, 25, 70, 71, 72):
        line = shopping.shopping_list([_need(code, 10)], {})["lines"][0]
        assert line["buy"]["close_color"], line["color"]


def test_spools_margin_and_cheaper_choice() -> None:
    result = shopping.shopping_list([_need(4, 950), _need(15, 100)], {15: 500.0})
    red, white = result["lines"]
    assert (red["with_margin"], red["missing"], red["buy"]["spools"]) == (1045, 1045, 2)
    assert red["buy"]["ready_settings"]
    assert red["cheaper"]["price"] < red["buy"]["price"]
    assert not red["cheaper"]["ready_settings"]
    assert (white["missing"], white["buy"], white["cheaper"]) == (0, None, None)
    assert result["spools"] == 2
    assert result["products_total"] == round(2 * red["buy"]["price_each"], 2)


def test_shipping_is_counted_once_per_shop() -> None:
    result = shopping.shopping_list([_need(4, 100), _need(15, 100), _need(72, 100)], {})
    orders = {order["shop"]: order for order in result["orders"]}
    assert (orders["Machines-3D"]["shipping"], orders["Machines-3D"]["shipping_from"]) == (
        8.2,
        True,
    )
    assert orders["Grossiste3D"]["shipping"] is None
    assert result["total"] == round(result["products_total"] + 8.2, 2)
    assert result["total_is_minimum"]
    many = shopping.shopping_list([_need(72, 3500)], {})  # 4 bobines : port offert
    assert (many["orders"][0]["shipping"], many["total_is_minimum"]) == (0, False)


def test_faithful_color_wins_over_price_and_unknown_is_told() -> None:
    dark_grey = shopping.shopping_list([_need(72, 10)], {})["lines"][0]
    assert dark_grey["buy"]["close_color"]
    assert dark_grey["cheaper"] is None  # le gris moins cher n'est qu'approchant
    nothing = shopping.shopping_list([Need("chrome", 383, "#E0E0E0", 10)], {})
    assert nothing["not_found"] == ["chrome"]
    assert (nothing["spools"], nothing["total"]) == (0, 0)


def test_only_real_prints_reduce_the_list(
    store: Store, plan: FabricationPlan, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert shopping.for_plan(store, plan)["lines"][0]["grams"] == 20
    desk = PrintDesk(store)
    desk.create_code(CODE)
    _approve(desk, plan)
    desk.send(plan, 1, bed_is_clear=True)
    _finish(monkeypatch)
    desk.sync()
    assert desk.done(plan, 1) == 1
    assert shopping.for_plan(store, plan)["lines"][0]["grams"] == 20
    monkeypatch.setattr(PrintDesk, "done", lambda self, plan, number: int(number == 1))
    monkeypatch.setattr(type(desk.printer), "name", "vraie")
    monkeypatch.setattr("brick_factory.project.prints.PrintDesk", lambda store: desk)
    assert shopping.for_plan(store, plan)["lines"][0]["grams"] == 10


def test_estimated_until_sliced(store: Store, plan: FabricationPlan) -> None:
    assert not shopping.for_plan(store, plan)["estimated"]
    plan.plates[0].sliced = None
    assert shopping.for_plan(store, plan)["estimated"]


def test_shown_everywhere_before_printing(store: Store, plan: FabricationPlan) -> None:
    version = store.version("tour")
    told = fabrication.summary(store, version, plan)["filament"]
    assert told["lines"][0]["buy"]["url"].startswith("https://")
    client = TestClient(create_app(store.settings), base_url="http://127.0.0.1")
    assert client.get("/api/projects/tour/versions/1/plates").json()["shopping"] == told
    set_stock(store, "filament", "", 4, 5)
    assert printing.overview(store)["filament"][0]["buy"]["missing"] == 17
    shown = CliRunner().invoke(app, ["plates", "tour", "--keep", "--no-slice"])
    assert shown.exit_code == 0, shown.output
    assert "rouge : 22 g, 5 g en stock" in shown.output
    assert told["lines"][0]["buy"]["url"] in shown.output
    assert "Total livré en France : au moins 28.12 €" in shown.output
