// Filament à acheter avant d'imprimer : meilleur prix trouvé, Bambu Lab pour comparer, et liens.
import "./shopping.css";
import { count, el, plural, sentence } from "./dom.js";

const day = new Intl.DateTimeFormat("fr-FR", { dateStyle: "long", timeZone: "UTC" });
export const euros = new Intl.NumberFormat("fr-FR", { style: "currency", currency: "EUR" });

// Coût d'un modèle : filament et électricité.
export function costText(cost) {
  if (!cost.complete) return `environ ${euros.format(cost.filament)} de filament, sans l'électricité tant que tout n'est pas découpé`;
  return `environ ${euros.format(cost.total)}, dont ${euros.format(cost.electricity)} d'électricité`;
}

export function offerLine(label, offer) {
  if (!offer) return null;
  const remarks = [
    offer.close_color ? "" : "teinte approchée",
    offer.equivalent ? "" : "qualité non vérifiée",
  ].filter(Boolean);
  return el(
    "p",
    { class: "shopping-offer" },
    `${label} : `,
    el(
      "a",
      { href: offer.url, target: "_blank", rel: "noopener noreferrer" },
      `${offer.product}, ${offer.shade}`,
    ),
    ` chez ${offer.shop}, ${plural(offer.spools, "bobine")} de ${count(offer.spool_grams / 1000)} kg, ${euros.format(offer.price)}`,
    remarks.length ? el("span", { class: "note" }, ` (${remarks.join(", ")})`) : null,
  );
}

function shipping(order) {
  if (order.shipping === null) {
    return "port affiché dans le panier" + (order.free_from ? `, gratuit dès ${euros.format(order.free_from)}` : "");
  }
  if (order.shipping === 0) return "livraison gratuite";
  return `port ${order.shipping_from ? "à partir de " : ""}${euros.format(order.shipping)}`;
}

export function shoppingList(list) {
  const about = list.estimated ? "environ " : "";
  return [
    el(
      "ul",
      { class: "shopping-lines" },
      list.lines.map((line) => {
        const swatch = el("span", { class: "shopping-swatch", "aria-hidden": "true" });
        swatch.style.backgroundColor = line.color_value;
        return el(
          "li",
          {},
          el(
            "p",
            {},
            swatch,
            el("strong", {}, sentence(line.color)),
            ` : ${about}${count(line.with_margin)} g`,
            line.in_stock ? `, ${count(line.in_stock)} g en stock` : "",
            line.missing ? "" : ", rien à acheter",
          ),
          offerLine("À acheter", line.buy),
          offerLine("En Bambu Lab", line.bambu),
          line.missing && !line.buy
            ? el("p", { class: "note" }, "Aucun ABS assez proche dans le catalogue : demande à Claude d'en chercher un.")
            : null,
        );
      }),
    ),
    list.spools
      ? [
          el(
            "ul",
            { class: "shopping-orders" },
            list.orders.map((order) => el("li", {}, `${order.shop} : ${euros.format(order.amount)}, ${shipping(order)}`)),
          ),
          el(
            "p",
            {},
            el("strong", {}, `Total livré en France : ${list.total_is_minimum ? "au moins " : ""}${euros.format(list.total)}`),
            ` pour ${plural(list.spools, "bobine")}.`,
          ),
        ]
      : null,
    el(
      "p",
      { class: "note" },
      `10 % de marge compris. Prix relevés le ${day.format(new Date(list.prices_checked))}, à vérifier sur le site.`,
    ),
    list.search_needed.length
      ? el(
          "p",
          { class: "shopping-search" },
          `Prix à rechercher sur le web : ${list.search_needed.join(", ")}. Demande à Claude « cherche le meilleur prix du filament ».`,
        )
      : null,
  ]
    .flat()
    .filter(Boolean);
}
