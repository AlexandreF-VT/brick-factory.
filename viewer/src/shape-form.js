// Les deux suites d'une forme lisse : l'imprimer telle quelle, ou la passer en briques.
import "./shape-form.css";
import { createJourney } from "./api.js";
import { count, el } from "./dom.js";
import { go } from "./router.js";

//: Plus grand côté qui tient sur le plateau, bordure comprise.
const LARGEST_CM = 26;

const labelled = (label, input, hint) =>
  el("label", { class: "field" }, el("span", {}, label), input, hint && el("span", { class: "note" }, hint));

export function printFields(shape) {
  const longest = Math.max(...shape.size_mm) / 10;
  const swatch = el("span", { class: "swatch" });
  const paint = (name) =>
    (swatch.style.backgroundColor = shape.colors.find((c) => c.name === name)?.value ?? "transparent");
  const select = el("select", { name: "color", onchange: ({ target }) => paint(target.value) },
    shape.colors.map((c) => el("option", { value: c.name, selected: c.name === shape.color }, c.name)));
  paint(shape.color);
  return el(
    "div",
    { class: "print-fields" },
    labelled("Plus grand côté, en cm",
      el("input", { name: "size_cm", type: "number", min: 0.5, max: LARGEST_CM, step: 0.1, required: true, value: Math.round(longest * 10) / 10 }),
      `Dessinée à ${count(Math.round(longest * 10) / 10)} cm. Le plateau accepte environ 23 cm de large et 26 cm de haut.`),
    labelled("Couleur de l'ABS", el("span", { class: "row" }, swatch, select)),
    labelled("Finesse", el("select", { name: "layer_height" },
      el("option", { value: "0.20" }, "Normale, plus rapide"),
      el("option", { value: "0.12" }, "Fine, plus lisse"))),
  );
}

export function readPrint(panel) {
  const value = (name) => panel.querySelector(`[name=${name}]`).value;
  const size = Number(value("size_cm").replace(",", ".")) * 10;
  if (!(size >= 5)) throw new Error("Donne une taille d'au moins 0,5 cm.");
  return { size_mm: size, color: value("color"), layer_height: Number(value("layer_height")) };
}

function form(fields, button, read) {
  const error = el("p", { class: "error", role: "alert", hidden: true });
  const node = el("form", {
    class: "stack",
    onsubmit: async (event) => {
      event.preventDefault();
      const submit = node.querySelector("[type=submit]");
      submit.disabled = true;
      error.hidden = true;
      try {
        go("parcours", (await createJourney(read(node))).id);
      } catch (failure) {
        error.textContent = failure.message;
        error.hidden = false;
      }
      submit.disabled = false;
    },
  }, fields, error, el("div", { class: "row" }, el("button", { type: "submit" }, button)));
  return node;
}

export const printForm = (shape) =>
  form(printFields(shape), "Préparer l'impression", (node) => ({
    source: "project", title: shape.project, ...readPrint(node),
  }));

export const bricksForm = (shape) =>
  form(
    labelled("Plus grand côté", el("select", { name: "size" },
      el("option", { value: 16 }, "Petit, 13 cm"),
      el("option", { value: 24, selected: true }, "Moyen, 19 cm"),
      el("option", { value: 36 }, "Grand, 29 cm"))),
    "Passer en briques",
    (node) => ({ source: "shape", title: shape.project, size: node.querySelector("[name=size]").value }),
  );
