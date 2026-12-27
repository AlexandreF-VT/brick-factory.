// Mosaïque : une photo devient un tableau de plots ronds. La photo ne quitte pas le Mac.
import "./new.css";
import "./maker.css";
import { createMosaic, previewMosaic } from "../api.js";
import { count, el, plural, sentence } from "../dom.js";
import { go } from "../router.js";

const LARGEST = 1600; // px : bien plus fin que 64 plots
const WAIT_MS = 180;
const SIZES = [
  ["16x16", "Petite, 13 × 13 cm"],
  ["32x32", "Carrée, 26 × 26 cm"],
  ["32x48", "Portrait, 26 × 38 cm"],
  ["48x32", "Paysage, 38 × 26 cm"],
  ["48x48", "Grande, 38 × 38 cm"],
  ["64x64", "Très grande, 51 × 51 cm"],
];
const TONES = [["gris", "Gris"], ["couleurs", "Couleurs"], ["sépia", "Sépia"]];

let form;
let photo = null;
let result;
let error;
let timer = 0;
let last = 0;

const field = (label, input, hint) =>
  el("label", { class: "field" }, el("span", {}, label), input, hint && el("span", { class: "note" }, hint));

const slider = (name, label, min, max, value) =>
  field(label, el("input", { type: "range", name, min, max, step: 0.05, value }));

// Réduite ici : l'aperçu suit les curseurs sans renvoyer 10 Mo, et le Mac sait lire ses HEIC.
async function reduce(file) {
  const url = URL.createObjectURL(file);
  try {
    const image = el("img", { src: url });
    await image.decode();
    const scale = Math.min(1, LARGEST / Math.max(image.naturalWidth, image.naturalHeight));
    const canvas = el("canvas", { width: Math.round(image.naturalWidth * scale), height: Math.round(image.naturalHeight * scale) });
    const context = canvas.getContext("2d");
    context.fillStyle = "#fff"; // fond d'une image transparente
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    return await new Promise((done) => canvas.toBlob((blob) => done(blob ?? file), "image/jpeg", 0.92));
  } catch {
    return file; // le moteur dira si le format lui convient
  } finally {
    URL.revokeObjectURL(url);
  }
}

function options() {
  const values = Object.fromEntries(new FormData(form));
  const [width, height] = values.size.split("x").map(Number);
  const numbers = ["max_colors", "contrast", "brightness", "zoom", "x", "y"];
  return {
    width, height, tones: values.tones, dither: "dither" in values,
    ...Object.fromEntries(numbers.map((name) => [name, Number(values[name])])),
  };
}

function fail(text) {
  error.textContent = text ? sentence(text) : "";
  error.hidden = !text;
}

function refresh() {
  clearTimeout(timer);
  if (!photo) return;
  timer = setTimeout(async () => {
    const mine = ++last;
    try {
      const found = await previewMosaic(photo, options());
      if (mine !== last) return;
      fail("");
      const [wide, tall] = found.size_mm.map((mm) => count(Math.round(mm / 10)));
      result.replaceChildren(
        el("img", { src: found.picture, alt: "Aperçu de la mosaïque" }),
        el("p", {}, `${wide} × ${tall} cm, ${plural(found.pieces, "pièce")}, ${plural(found.colors.length, "couleur")}.`),
        el("ul", { class: "tones-list" }, found.colors.map((c) => {
          const swatch = el("span", { class: "swatch" });
          swatch.style.backgroundColor = c.value;
          return el("li", {}, swatch, `${c.name}, ${count(c.count)}`);
        })),
      );
    } catch (failure) {
      if (mine === last) fail(failure.message);
    }
  }, WAIT_MS);
}

async function take(file) {
  if (!file) return;
  if (!file.type.startsWith("image/") && !/\.hei[cf]$/i.test(file.name)) return fail("Choisis une photo.");
  photo = await reduce(file);
  form.querySelector(".chosen").textContent = file.name;
  form.querySelector("[type=submit]").disabled = false;
  refresh();
}

async function submit(event) {
  event.preventDefault();
  if (!photo) return fail("Choisis une photo.");
  const button = form.querySelector("[type=submit]");
  button.disabled = true;
  try {
    const made = await createMosaic(photo, options(), form.elements.title.value.trim());
    go("modele", `${made.project}/${made.version}`);
  } catch (failure) {
    fail(failure.message);
  }
  button.disabled = false;
}

export default {
  id: "mosaique",
  label: null,
  parent: "accueil",
  mount(root) {
    const picker = el("input", { type: "file", class: "picker", accept: "image/*,.heic,.heif", "aria-label": "Choisir la photo" });
    picker.addEventListener("change", () => take(picker.files[0]));
    const zone = el("label", { class: "drop" }, el("strong", {}, "Choisir la photo"),
      el("span", { class: "note" }, "Un visage bien éclairé, sur un fond simple. La photo reste sur ton Mac."),
      picker, el("span", { class: "button" }, "Parcourir…"), el("span", { class: "note chosen" }, "ou glisse-la ici"));
    zone.addEventListener("dragover", () => zone.classList.add("over"));
    zone.addEventListener("dragleave", () => zone.classList.remove("over"));
    zone.addEventListener("drop", (event) => {
      zone.classList.remove("over");
      take(event.dataTransfer.files[0]);
    });
    error = el("p", { class: "error", role: "alert", hidden: true });
    form = el("form", { onsubmit: submit, oninput: refresh },
      zone,
      field("Nom du projet", el("input", { name: "title", required: true, maxLength: 80, placeholder: "Portrait de Léa", autocomplete: "off" })),
      el("div", { class: "pair" },
        field("Taille", el("select", { name: "size" }, SIZES.map(([value, text]) => el("option", { value, selected: value === "32x32" }, text)))),
        field("Teintes", el("select", { name: "tones" }, TONES.map(([value, text]) => el("option", { value }, text)))),
        field("Couleurs, au plus", el("input", { name: "max_colors", type: "number", min: 2, max: 12, value: 6, required: true }), "Une bobine chacune."),
        slider("zoom", "Zoom", 1, 6, 1),
        slider("x", "Cadrage, gauche à droite", 0, 1, 0.5),
        slider("y", "Cadrage, haut en bas", 0, 1, 0.5),
        slider("contrast", "Contraste", 0.5, 2.5, 1.2),
        slider("brightness", "Clarté", 0.5, 1.8, 1)),
      el("label", { class: "consent" }, el("input", { type: "checkbox", name: "dither" }),
        el("span", {}, "Mélanger les teintes : plus de nuances de loin, plus de grain de près")),
      error,
      el("div", { class: "row" },
        el("button", { type: "submit", class: "primary", disabled: true }, "Créer la mosaïque"), el("a", { href: "#accueil" }, "Annuler")));
    result = el("div", { class: "result" }, el("p", { class: "note" }, "L'aperçu apparaît ici dès que la photo est choisie."));
    root.append(el("div", { class: "wide new maker" }, el("div", { class: "stack" }, el("h1", {}, "Une mosaïque"), form), result));
  },
};
