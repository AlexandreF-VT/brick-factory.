"""Liste d'achat avant d'imprimer : grammes par couleur, bobines à acheter, prix et lien.

Règle d'Alexandre : le meilleur prix, livré en France, pour une qualité équivalente à l'ABS de
Bambu Lab. Claude cherche sur le web et note ce qu'il trouve (``record_offers``) ; le catalogue
(``profiles/shop/abs.toml``) sert de point de départ. L'app ne lit aucun site elle-même et rien
n'est jamais commandé d'ici : Alexandre achète.
"""

from __future__ import annotations

import datetime as dt
import itertools
import json
import math
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field, ValidationError

from brick_factory.config import get_settings
from brick_factory.errors import BrickFactoryError
from brick_factory.fabrication.profiles import load_filament

if TYPE_CHECKING:
    from brick_factory.fabrication.planning import FabricationPlan
    from brick_factory.project.store import Store

MARGIN = 0.10
"""Ratés, purges et amorces de bobine, en plus du poids des plateaux."""
SEARCH_DAYS = 7
"""Au-delà, Claude refait la recherche de prix d'une couleur."""
OFFER_DAYS = 14
"""Au-delà, une offre trouvée sur le web n'est plus proposée."""
UNKNOWN_SHIPPING = 8.0
"""Port supposé, seulement pour comparer, quand la boutique ne l'affiche que dans le panier."""
TOLERANCE_MM = 0.03
"""Tolérance de diamètre de l'ABS de Bambu Lab."""
NOZZLE_C = 270
"""Température de buse de notre découpe (profil « Bambu ABS »)."""
MAX_SHOPS = 10
OFFERS_FILE = "filament_offers.json"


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
    equivalent: bool
    bambu: bool = False
    shades: list[Shade]
    checked: dt.date | None = None
    """Date de l'offre trouvée sur le web ; vide pour le catalogue."""


class Shop(BaseModel):
    """Livraison vers la France : ``shipping`` vide si elle n'est connue que dans le panier."""

    name: str
    shipping: float | None = Field(None, ge=0)
    starts_at: bool = Field(False, alias="from")
    free_from: float | None = None

    def cost(self, amount: float) -> float | None:
        if self.free_from is not None and round(amount, 2) >= self.free_from:
            return 0.0
        return self.shipping


class Catalog(BaseModel):
    checked: dt.date
    shop: list[Shop]
    product: list[Product]


class Offer(BaseModel):
    """Offre d'ABS 1,75 mm trouvée sur le web, vérifiée sur la page de la boutique."""

    color: str | int = Field(description="Couleur LEGO à remplacer : nom français ou code LDraw")
    product: str = Field(min_length=2, description="Marque et gamme, sans la couleur")
    shade: str = Field(min_length=1, description="Nom de la teinte dans la boutique")
    close_color: bool = Field(description="false si la teinte n'est qu'approchante")
    shop: str = Field(min_length=2)
    url: str = Field(pattern=r"^https://[^\s]+$", description="Page exacte du produit")
    price_ttc: float = Field(gt=0, le=200, description="Prix d'une bobine en euros, TVA comprise")
    grams: int = Field(ge=250, le=10_000, description="Poids de filament par bobine")
    shipping: float | None = Field(
        description="Port vers la France, TTC ; null si la boutique ne le dit que dans le panier"
    )
    free_from: float | None = Field(None, gt=0, description="Port gratuit dès ce montant")
    tolerance_mm: float = Field(gt=0, description="Tolérance de diamètre annoncée, en mm")
    nozzle_max_c: int = Field(description="Température de buse maximale annoncée")
    bambu: bool = Field(False, description="true pour l'ABS de Bambu Lab lui-même")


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


def _saved(store: Store) -> dict[str, Any]:
    try:
        saved = json.loads((store.settings.data_dir / OFFERS_FILE).read_text(encoding="utf-8"))
        return {"searched": dict(saved["searched"]), "offers": list(saved["offers"])}
    except (OSError, ValueError, KeyError, TypeError):
        return {"searched": {}, "offers": []}


def _age(day: str) -> int:
    """Jours écoulés ; une date illisible ou à venir compte comme périmée."""
    try:
        age = (dt.date.today() - dt.date.fromisoformat(day)).days
    except ValueError:
        return OFFER_DAYS + 1
    return age if age >= 0 else OFFER_DAYS + 1


def record_offers(store: Store, offers: list[Offer], searched: list[int]) -> None:
    """Garde le résultat d'une recherche : il remplace les offres de ces couleurs.

    ``searched`` : codes des couleurs cherchées, même sans rien trouver de mieux.
    """
    from brick_factory.fabrication.build import write_text
    from brick_factory.parts.colors import resolve_color

    today = dt.date.today().isoformat()
    fresh = []
    for offer in offers:
        what = f"{offer.product} ({offer.shop})"
        if offer.tolerance_mm > TOLERANCE_MM:
            raise BrickFactoryError(
                f"{what} : tolérance de ±{offer.tolerance_mm} mm, moins bonne que Bambu Lab "
                f"(±{TOLERANCE_MM} mm)"
            )
        if offer.nozzle_max_c < NOZZLE_C:
            raise BrickFactoryError(
                f"{what} : prévu jusqu'à {offer.nozzle_max_c} °C, notre découpe monte à "
                f"{NOZZLE_C} °C"
            )
        code = resolve_color(offer.color, store.settings.ldraw_library).code
        fresh.append({**offer.model_dump(), "color": code, "checked": today})
    done = {*searched, *(line["color"] for line in fresh)}
    saved = _saved(store)
    kept = [
        o for o in saved["offers"] if o["color"] not in done and _age(o["checked"]) <= OFFER_DAYS
    ]
    searches = {**saved["searched"], **{str(code): today for code in done}}
    store.settings.data_dir.mkdir(parents=True, exist_ok=True)
    write_text(
        store.settings.data_dir / OFFERS_FILE,
        json.dumps({"searched": searches, "offers": kept + fresh}, ensure_ascii=False, indent=1),
    )


def current_catalog(store: Store) -> Catalog:
    """Catalogue complété par les offres récentes trouvées sur le web, port compris."""
    catalog = load_catalog(store.settings.profiles_dir)
    shops = {shop.name.casefold(): shop for shop in catalog.shop}
    products = []
    for line in _saved(store)["offers"]:
        try:
            offer, day = Offer.model_validate(line), dt.date.fromisoformat(line["checked"])
        except (ValidationError, ValueError, KeyError, TypeError):
            continue
        if _age(day.isoformat()) > OFFER_DAYS:
            continue
        code = int(offer.color)
        shop = Shop(name=offer.shop, shipping=offer.shipping, free_from=offer.free_from)
        known = shops.get(offer.shop.casefold())
        if known is not None:
            shop.name = known.name
        shops[offer.shop.casefold()] = shop
        products.append(
            Product(
                name=offer.product,
                shop=shop.name,
                url=offer.url,
                price=offer.price_ttc,
                grams=offer.grams,
                equivalent=True,
                bambu=offer.bambu,
                shades=[
                    Shade(
                        name=offer.shade,
                        match=[code] if offer.close_color else [],
                        near=[] if offer.close_color else [code],
                    )
                ],
                checked=day,
            )
        )
    # Une page relue sur le web remplace son ancien prix.
    renewed = {(p.url, code) for p in products for s in p.shades for code in (*s.match, *s.near)}
    old = []
    for product in catalog.product:
        shades = [
            Shade(
                name=s.name,
                match=[c for c in s.match if (product.url, c) not in renewed],
                near=[c for c in s.near if (product.url, c) not in renewed],
            )
            for s in product.shades
        ]
        old.append(product.model_copy(update={"shades": shades}))
    return Catalog(checked=catalog.checked, shop=list(shops.values()), product=products + old)


def _matches(code: int, catalog: Catalog) -> list[_Match]:
    return [
        _Match(product, shade.name, code in shade.match)
        for product in catalog.product
        for shade in product.shades
        if code in shade.match or code in shade.near
    ]


def _best(matches: list[_Match]) -> list[_Match]:
    """Ceux entre lesquels seul le prix décide : la teinte passe d'abord, puis la qualité."""
    top = max(((m.close, m.product.equivalent) for m in matches), default=None)
    return [m for m in matches if (m.close, m.product.equivalent) == top]


def price_per_kg(code: int, catalog: Catalog) -> float:
    """€ par kg du filament conseillé pour cette couleur, sinon du moins cher équivalent."""
    found = [m.product for m in _best(_matches(code, catalog))] or [
        p for p in catalog.product if p.equivalent
    ]
    return min(p.price / p.grams for p in found) * 1000


def _spools(match: _Match, missing: float) -> int:
    return math.ceil(missing / match.product.grams)


def _price(match: _Match, missing: float) -> float:
    return _spools(match, missing) * match.product.price


def _basket(wanted: list[tuple[int, list[_Match]]], catalog: Catalog) -> list[_Match]:
    """Un filament par couleur, au total le plus bas une fois livré.

    Chaque ``wanted`` : grammes manquants et filaments possibles. Le port se paie une fois par
    boutique, donc tout prendre au même endroit peut coûter moins cher.
    """
    shops = {shop.name: shop for shop in catalog.shop}
    names = sorted({m.product.shop for _, matches in wanted for m in matches})
    if len(names) > MAX_SHOPS:  # trop de combinaisons : le moins cher de chaque couleur
        return [min(matches, key=lambda m: _price(m, missing)) for missing, matches in wanted]
    best: tuple[float, list[_Match]] | None = None
    for size in range(1, len(names) + 1):
        for allowed in itertools.combinations(names, size):
            chosen: list[_Match] = []
            amounts: dict[str, float] = {}
            for missing, matches in wanted:
                here = [m for m in matches if m.product.shop in allowed]
                if not here:
                    break
                pick = min(here, key=lambda m: _price(m, missing))
                chosen.append(pick)
                shop = pick.product.shop
                amounts[shop] = amounts.get(shop, 0.0) + _price(pick, missing)
            if len(chosen) < len(wanted):
                continue
            total = 0.0
            for name, amount in amounts.items():
                cost = shops[name].cost(amount)
                total += amount + (UNKNOWN_SHIPPING if cost is None else cost)
            if best is None or total < best[0] - 0.005:
                best = (total, chosen)
    return best[1] if best else []


def _offer(match: _Match, missing: float, catalog: Catalog) -> dict[str, Any]:
    product = match.product
    return {
        "product": product.name,
        "shade": match.shade,
        "close_color": match.close,
        "bambu": product.bambu,
        "equivalent": product.equivalent,
        "shop": product.shop,
        "url": product.url,
        "spools": _spools(match, missing),
        "spool_grams": product.grams,
        "price_each": product.price,
        "price": round(_price(match, missing), 2),
        "checked": (product.checked or catalog.checked).isoformat(),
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
        cost = shop.cost(amount)
        orders.append(
            {
                "shop": name,
                "amount": round(amount, 2),
                "shipping": cost,
                "shipping_from": shop.starts_at and cost != 0,
                "free_from": shop.free_from,
            }
        )
    return orders


def shopping_list(
    needs: Iterable[Need],
    stock: dict[int, float],
    catalog: Catalog | None = None,
    searched: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Une ligne par couleur : ce qui manque, l'achat conseillé, et Bambu Lab pour comparer.

    ``searched`` : date de la dernière recherche de prix, par code couleur.
    ``search_needed`` : couleurs à acheter dont Claude doit (re)chercher le prix.
    """
    catalog = catalog or load_catalog()
    lines: list[dict[str, Any]] = []
    wanted: list[tuple[int, list[_Match]]] = []
    to_buy: list[dict[str, Any]] = []
    search = []
    for need in sorted(needs, key=lambda n: n.color):
        have = stock.get(need.code, 0.0)
        total = math.ceil(need.grams * (1 + MARGIN))
        missing = max(0, math.ceil(total - have))
        line: dict[str, Any] = {
            "color": need.color,
            "color_value": need.value,
            "grams": round(need.grams, 1),
            "with_margin": total,
            "in_stock": round(have),
            "missing": missing,
            "buy": None,
            "bambu": None,
        }
        lines.append(line)
        if not missing:
            continue
        if _age((searched or {}).get(str(need.code), "")) > SEARCH_DAYS:
            search.append(need.color)
        matches = _matches(need.code, catalog)
        if matches:
            wanted.append((missing, _best(matches)))
            to_buy.append(line)
        if reference := [m for m in matches if m.product.bambu and m.close]:
            cheapest = min(reference, key=lambda m: _price(m, missing))
            line["bambu"] = _offer(cheapest, missing, catalog)
    for line, (missing, _), match in zip(to_buy, wanted, _basket(wanted, catalog), strict=True):
        line["buy"] = _offer(match, missing, catalog)
        if match.product.bambu:
            line["bambu"] = None
    lines.sort(key=lambda line: -line["missing"])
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
        "prices_checked": min((b["checked"] for b in bought), default=catalog.checked.isoformat()),
        "not_found": [line["color"] for line in lines if line["missing"] and not line["buy"]],
        "search_needed": search,
    }


def for_colors(store: Store, needs: Iterable[Need], stock: dict[int, float]) -> dict[str, Any]:
    """Liste d'achat avec les dernières offres trouvées sur le web."""
    return shopping_list(needs, stock, current_catalog(store), _saved(store)["searched"])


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
        **for_colors(store, needs.values(), filament_stock(store)),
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
        for label, offer in (("acheter", line["buy"]), ("en Bambu Lab", line["bambu"])):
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
    if result["search_needed"]:
        told.append(
            "  Prix à rechercher : demande à Claude « cherche le meilleur prix du filament » ("
            + ", ".join(result["search_needed"])
            + ")"
        )
    return told


def _shipping(order: dict[str, Any]) -> str:
    if order["shipping"] is None:
        free = f" (gratuit dès {order['free_from']:.0f} €)" if order["free_from"] else ""
        return f"port affiché dans le panier{free}"
    if order["shipping"] == 0:
        return "livraison gratuite"
    return f"port {'à partir de ' if order['shipping_from'] else ''}{order['shipping']:.2f} €"


def _remarks(offer: dict[str, Any]) -> str:
    notes = []
    if not offer["close_color"]:
        notes.append("teinte approchée")
    if not offer["equivalent"]:
        notes.append("qualité non vérifiée")
    return f" ({', '.join(notes)})" if notes else ""
