"""Liste d'achat avant d'imprimer : grammes par couleur, bobines à acheter, prix et lien.

Le catalogue (``profiles/shop/abs.toml``) est relevé à la main : ni prix ni stock ne sont lus
en direct. Rien n'est jamais commandé d'ici, Alexandre achète lui-même.
"""

from __future__ import annotations

import datetime as dt
import math
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

from brick_factory.config import get_settings
from brick_factory.fabrication.profiles import load_filament

if TYPE_CHECKING:
    from brick_factory.fabrication.planning import FabricationPlan
    from brick_factory.project.store import Store

MARGIN = 0.10
"""Ratés, purges et amorces de bobine, en plus du poids des plateaux."""


class Shade(BaseModel):
    name: str
    match: list[int]
    near: list[int]


class Product(BaseModel):
    name: str
    shop: str
    url: str
    price: float = Field(gt=0)
    grams: int = Field(gt=0)
    level: int = Field(ge=1, le=3)
    shades: list[Shade]


class Shop(BaseModel):
    """Livraison vers la France : ``shipping`` vide si elle n'est connue que dans le panier."""

    name: str
    shipping: float | None = Field(None, ge=0)
    starts_at: bool = Field(False, alias="from")
    free_from: float | None = None


class Catalog(BaseModel):
    checked: dt.date
    shop: list[Shop]
    product: list[Product]


@dataclass(frozen=True, slots=True)
class Need:
    color: str
    code: int
    value: str
    grams: float
    """Poids des plateaux, sans la marge."""


@dataclass(frozen=True, slots=True)
class _Match:
    product: Product
    shade: str
    close: bool


def load_catalog(profiles_dir: Path | None = None) -> Catalog:
    folder = profiles_dir or get_settings().profiles_dir
    with (folder / "shop" / "abs.toml").open("rb") as handle:
        return Catalog.model_validate(tomllib.load(handle))


def _matches(code: int, catalog: Catalog) -> list[_Match]:
    """Filaments possibles, le meilleur d'abord : teinte, puis réglages prêts, puis prix."""
    found = [
        _Match(product, shade.name, code in shade.match)
        for product in catalog.product
        for shade in product.shades
        if code in shade.match or code in shade.near
    ]
    return sorted(
        found, key=lambda m: (not m.close, m.product.level, m.product.price / m.product.grams)
    )


def _offer(match: _Match, missing: float) -> dict[str, Any]:
    spools = math.ceil(missing / match.product.grams)
    return {
        "product": match.product.name,
        "shade": match.shade,
        "close_color": match.close,
        "ready_settings": match.product.level == 1,
        "shop": match.product.shop,
        "url": match.product.url,
        "spools": spools,
        "spool_grams": match.product.grams,
        "price_each": match.product.price,
        "price": round(spools * match.product.price, 2),
    }


def _orders(offers: list[dict[str, Any]], catalog: Catalog) -> list[dict[str, Any]]:
    """Une commande par boutique, avec ses frais de port.

    ``shipping`` : None si la boutique ne les donne que dans le panier ; ``shipping_from`` :
    ils peuvent être plus élevés.
    """
    amounts: dict[str, float] = {}
    for offer in offers:
        amounts[offer["shop"]] = amounts.get(offer["shop"], 0.0) + offer["price"]
    shops = {shop.name: shop for shop in catalog.shop}
    orders = []
    for name, amount in amounts.items():
        shop = shops[name]
        free = shop.free_from is not None and round(amount, 2) >= shop.free_from
        orders.append(
            {
                "shop": name,
                "amount": round(amount, 2),
                "shipping": 0.0 if free else shop.shipping,
                "shipping_from": shop.starts_at and not free,
                "free_from": shop.free_from,
            }
        )
    return orders


def shopping_list(
    needs: Iterable[Need], stock: dict[int, float], catalog: Catalog | None = None
) -> dict[str, Any]:
    """Une ligne par couleur, avec ce qui manque, l'achat conseillé et un choix moins cher."""
    catalog = catalog or load_catalog()
    lines = []
    for need in needs:
        have = stock.get(need.code, 0.0)
        wanted = math.ceil(need.grams * (1 + MARGIN))
        missing = max(0, math.ceil(wanted - have))
        line: dict[str, Any] = {
            "color": need.color,
            "color_value": need.value,
            "grams": round(need.grams, 1),
            "with_margin": wanted,
            "in_stock": round(have),
            "missing": missing,
            "buy": None,
            "cheaper": None,
        }
        if missing and (matches := _matches(need.code, catalog)):
            best = line["buy"] = _offer(matches[0], missing)
            others = [_offer(m, missing) for m in matches[1:] if m.close or not matches[0].close]
            cheaper = min(others, key=lambda o: o["price"], default=None)
            if cheaper and cheaper["price"] < best["price"]:
                line["cheaper"] = cheaper
        lines.append(line)
    lines.sort(key=lambda line: (-line["missing"], line["color"]))
    bought = [line["buy"] for line in lines if line["buy"]]
    orders = _orders(bought, catalog)
    products = sum(b["price"] for b in bought)
    return {
        "lines": lines,
        "spools": sum(b["spools"] for b in bought),
        "orders": orders,
        "products_total": round(products, 2),
        "total": round(products + sum(o["shipping"] or 0.0 for o in orders), 2),
        "total_is_minimum": any(o["shipping"] is None or o["shipping_from"] for o in orders),
        "prices_checked": catalog.checked.isoformat(),
        "not_found": [line["color"] for line in lines if line["missing"] and not line["buy"]],
    }


def for_plan(store: Store, plan: FabricationPlan) -> dict[str, Any]:
    """Ce qu'il faut acheter pour les plateaux pas encore vraiment imprimés.

    ``estimated`` : au moins un plateau n'est pas découpé, son poids est un majorant.
    """
    from brick_factory.fabrication.build import grams
    from brick_factory.project.prints import PrintDesk, filament_stock

    desk = PrintDesk(store)
    simulated = desk.printer.name == "simulated"  # n'a consommé aucun filament
    left = [p for p in plan.plates if simulated or not desk.done(plan, p.number)]
    density = load_filament(plan.options.filament).density_g_cm3
    needs: dict[int, Need] = {}
    for plate in left:
        before = needs.get(plate.color_code)
        needs[plate.color_code] = Need(
            plate.color_name,
            plate.color_code,
            plate.color_value,
            (before.grams if before else 0.0) + grams(plate, density),
        )
    return {
        **shopping_list(needs.values(), filament_stock(store)),
        "estimated": any(p.sliced is None for p in left),
    }


def describe(result: dict[str, Any]) -> list[str]:
    """La liste en quelques lignes de texte, pour le Terminal."""
    if not result["lines"]:
        return []
    about = "environ " if result["estimated"] else ""
    told = ["ABS nécessaire (10 % de marge compris) :"]
    for line in result["lines"]:
        head = f"  {line['color']} : {about}{line['with_margin']} g"
        if line["in_stock"]:
            head += f", {line['in_stock']} g en stock"
        told.append(head if line["missing"] else f"{head}, rien à acheter")
        for label, offer in (("acheter", line["buy"]), ("moins cher", line["cheaper"])):
            if offer:
                told.append(
                    f"    {label} : {offer['spools']} × {offer['product']}, {offer['shade']}, "
                    f"{offer['price']:.2f} € chez {offer['shop']}{_remarks(offer)}"
                )
                told.append(f"      {offer['url']}")
    for color in result["not_found"]:
        told.append(f"  ! {color} : aucun ABS assez proche dans le catalogue")
    if result["spools"]:
        for order in result["orders"]:
            told.append(f"  {order['shop']} : {order['amount']:.2f} €, {_shipping(order)}")
        least = "au moins " if result["total_is_minimum"] else ""
        told.append(
            f"  Total livré en France : {least}{result['total']:.2f} €, "
            f"prix du {result['prices_checked']}"
        )
    return told


def _shipping(order: dict[str, Any]) -> str:
    if order["shipping"] is None:
        return f"port affiché dans le panier (gratuit dès {order['free_from']:.0f} €)"
    if order["shipping"] == 0:
        return "livraison gratuite"
    return f"port {'à partir de ' if order['shipping_from'] else ''}{order['shipping']:.2f} €"


def _remarks(offer: dict[str, Any]) -> str:
    notes = []
    if not offer["close_color"]:
        notes.append("teinte approchée")
    if not offer["ready_settings"]:
        notes.append("température et débit à régler")
    return f" ({', '.join(notes)})" if notes else ""
