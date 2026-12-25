"""Liste d'achat : grammes par couleur, bobines, filament conseillé et lien."""

import datetime as dt
import json
from typing import Any

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from brick_factory.api.app import create_app
from brick_factory.cli import app
from brick_factory.errors import BrickFactoryError
from brick_factory.fabrication import build as fabrication
from brick_factory.fabrication import shopping
from brick_factory.fabrication.planning import FabricationPlan
from brick_factory.fabrication.shopping import Catalog, Need, Offer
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


def _found(**changes: Any) -> Offer:
    values: dict[str, Any] = {
        "color": "rouge", "product": "Marque ABS", "shade": "Rouge", "close_color": True,
        "shop": "Boutique", "url": "https://exemple.fr/abs-rouge", "price_ttc": 10.0,
        "grams": 1000, "shipping": 0.0, "tolerance_mm": 0.02, "nozzle_max_c": 270,
    }  # fmt: skip
    return Offer.model_validate(values | changes)


def test_spools_margin_and_bambu_reference() -> None:
    result = shopping.shopping_list([_need(4, 950), _need(15, 100)], {15: 500.0})
    red, white = result["lines"]
    assert (red["with_margin"], red["missing"], red["buy"]["spools"]) == (1045, 1045, 2)
    assert red["buy"]["equivalent"] and not red["buy"]["bambu"]
    assert red["bambu"]["bambu"] and red["bambu"]["price"] > red["buy"]["price"]
    assert (white["missing"], white["buy"], white["bambu"]) == (0, None, None)
    assert result["spools"] == 2
    assert result["products_total"] == round(2 * red["buy"]["price_each"], 2)


def _catalog(*products: tuple[str, float, int, bool], shops: dict[str, float | None]) -> Catalog:
    return Catalog.model_validate(
        {
            "checked": "2026-12-25",
            "shop": [{"name": n, "shipping": s, "free_from": 69} for n, s in shops.items()],
            "product": [
                {
                    "name": f"ABS {shop}", "shop": shop, "url": "https://exemple.fr",
                    "price": price, "grams": 1000, "equivalent": good,
                    "shades": [{"name": "x", "match": [code], "near": []}],
                }
                for shop, price, code, good in products
            ],
        }
    )  # fmt: skip


def test_delivered_total_decides_not_the_shelf_price() -> None:
    catalog = _catalog(
        ("A", 15, 4, True), ("A", 15, 15, True), ("B", 12, 4, True), shops={"A": 5, "B": 9}
    )
    both = shopping.shopping_list([_need(4, 10), _need(15, 10)], {}, catalog)
    assert [o["shop"] for o in both["orders"]] == ["A"]  # le rouge de B ajouterait 9 € de port
    assert both["total"] == 35
    many = shopping.shopping_list([_need(4, 3500), _need(15, 10)], {}, catalog)
    assert {o["shop"]: o["shipping"] for o in many["orders"]} == {"A": 0}  # 5 bobines, port offert


def test_unverified_quality_is_only_a_fallback() -> None:
    catalog = _catalog(
        ("A", 5, 4, False), ("B", 20, 4, True), ("A", 5, 15, False), shops={"A": 0, "B": None}
    )
    red, white = shopping.shopping_list([_need(4, 20), _need(15, 10)], {}, catalog)["lines"]
    assert (red["buy"]["shop"], red["buy"]["equivalent"]) == ("B", True)
    assert (white["buy"]["shop"], white["buy"]["equivalent"]) == ("A", False)


def test_faithful_color_wins_over_price_and_unknown_is_told() -> None:
    dark_grey = shopping.shopping_list([_need(72, 10)], {})["lines"][0]
    assert dark_grey["buy"]["close_color"]  # le gris moins cher n'est qu'approchant
    nothing = shopping.shopping_list([Need("chrome", 383, "#E0E0E0", 10)], {})
    assert nothing["not_found"] == ["chrome"]
    assert (nothing["spools"], nothing["total"]) == (0, 0)


def test_web_offers_are_used_then_expire(
    store: Store, plan: FabricationPlan, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = shopping.for_plan(store, plan)
    assert before["search_needed"] == ["rouge"]
    shopping.record_offers(store, [_found()], [4, 15])
    after = shopping.for_plan(store, plan)
    assert after["search_needed"] == []
    assert after["lines"][0]["buy"]["url"] == "https://exemple.fr/abs-rouge"
    assert after["total"] == 10
    assert after["prices_checked"] == dt.date.today().isoformat()
    # Une nouvelle recherche remplace l'ancienne, même si elle ne trouve rien de mieux.
    shopping.record_offers(store, [], [4])
    assert shopping.for_plan(store, plan)["lines"][0]["buy"] == before["lines"][0]["buy"]
    shopping.record_offers(store, [_found()], [])
    path = store.settings.data_dir / shopping.OFFERS_FILE
    for days, searched, kept in ((8, False, True), (15, False, False)):
        day = (dt.date.today() - dt.timedelta(days=days)).isoformat()
        saved = json.loads(path.read_text())
        saved["searched"]["4"] = saved["offers"][0]["checked"] = day
        path.write_text(json.dumps(saved))
        late = shopping.for_plan(store, plan)
        assert (late["search_needed"] == []) is searched
        assert (late["lines"][0]["buy"]["shop"] == "Boutique") is kept
    path.write_text("abîmé")
    assert shopping.for_plan(store, plan)["lines"][0]["buy"] == before["lines"][0]["buy"]


def test_reread_page_replaces_the_catalog_price(store: Store) -> None:
    known = next(p for p in shopping.load_catalog().product if p.name == "SUNLU ABS")
    shopping.record_offers(
        store, [_found(product=known.name, shop=known.shop, url=known.url, price_ttc=15.5)], []
    )
    line = shopping.for_colors(store, [_need(4, 10)], {})["lines"][0]
    assert line["buy"]["price"] == 15.5


@pytest.mark.parametrize(
    ("changes", "why"), [({"tolerance_mm": 0.05}, "tolérance"), ({"nozzle_max_c": 250}, "250 °C")]
)
def test_lower_quality_is_refused(store: Store, changes: dict[str, Any], why: str) -> None:
    with pytest.raises(BrickFactoryError, match=why):
        shopping.record_offers(store, [_found(**changes)], [])
    assert not (store.settings.data_dir / shopping.OFFERS_FILE).exists()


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
    assert "Total livré en France : 12.39 €" in shown.output
