// Filament à acheter avant d'imprimer : conseillé, moins cher, prix et lien vers la boutique.
import "./shopping.css";
import { count, el, plural, sentence } from "./dom.js";

const day = new Intl.DateTimeFormat("fr-FR", { dateStyle: "long", timeZone: "UTC" });
const euros = new Intl.NumberFormat("fr-FR", { style: "currency", currency: "EUR" });

export function offerLine(label, offer) {
  if (!offer) return null;
  const remarks = [
    offer.close_color ? "" : "teinte approchée",
    offer.ready_settings ? "" : "température et débit à régler",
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
          offerLine("Moins cher", line.cheaper),
          line.missing && !line.buy
            ? el("p", { class: "note" }, "Aucun ABS assez proche dans le catalogue : demande à Claude d'en chercher un.")
            : null,
        );
      }),
    ),
    list.spools
      ? el("p", {}, el("strong", {}, `Total : ${plural(list.spools, "bobine")}, ${euros.format(list.total)}`), " hors livraison.")
      : null,
    el(
      "p",
      { class: "note" },
      `10 % de marge compris. Prix relevés le ${day.format(new Date(list.prices_checked))}, à vérifier sur le site.`,
    ),
  ].filter(Boolean);
}
