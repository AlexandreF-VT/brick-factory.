// Affichage : clair ou sombre, taille du texte. Réglages propres à cette fenêtre (app ou
// navigateur), gardés par elle ; index.html les remet avant le premier dessin de la page.
import "./display.css";
import { el } from "./dom.js";

//: Émis quand les couleurs changent, par un réglage ou par le Mac.
export const THEME = "display-theme";

const KEY = "affichage";
const root = document.documentElement;
const system = window.matchMedia("(prefers-color-scheme: dark)");

const THEMES = [["", "Comme le Mac"], ["light", "Clair"], ["dark", "Sombre"]];
// Tailles du texte courant, en px : de l'une à l'autre, le nombre d'or en quatre pas (× φ^¼).
const TEXTS = [["", "Normal", 16], ["large", "Grand", 18], ["larger", "Très grand", 21]];
// Largeurs de fenêtre, pour un texte normal, sous lesquelles la mise en page se resserre.
const WIDTHS = [["tight", 987], ["tighter", 843]];

export const isDark = () => (root.dataset.theme ? root.dataset.theme === "dark" : system.matches);

// Un texte plus grand prend plus de place : la fenêtre compte alors comme plus étroite.
function fit() {
  const scale = parseFloat(getComputedStyle(root).fontSize) / 16;
  for (const [name, width] of WIDTHS) root.classList.toggle(name, window.innerWidth / scale <= width);
}

function choose(name, value) {
  if (value) root.dataset[name] = value;
  else delete root.dataset[name];
  const { theme, text } = root.dataset;
  try {
    localStorage.setItem(KEY, JSON.stringify({ theme, text }));
  } catch {
    // Pas de mémoire ici : le réglage tient jusqu'à la fermeture.
  }
  if (name === "theme") window.dispatchEvent(new Event(THEME));
  else fit();
}

const group = (name, title, options) =>
  el("fieldset", {},
    el("legend", {}, title),
    options.map(([value, label, size]) =>
      el("label", { style: size ? `font-size: ${size}px` : null },
        el("input", {
          type: "radio", name, value, checked: (root.dataset[name] ?? "") === value,
          onchange: () => choose(name, value),
        }),
        label)));

// `visit` relance la visite guidée.
export function displayMenu(visit) {
  const button = el("button", {
    type: "button", id: "display-open", title: "Affichage", "aria-label": "Affichage",
    "aria-expanded": "false", "aria-controls": "display",
    onclick: () => toggle(panel.hidden),
  }, "Aa");
  const panel = el("div", { id: "display", class: "box", hidden: true, role: "group", "aria-label": "Affichage" },
    group("theme", "Couleurs", THEMES),
    group("text", "Taille du texte", TEXTS),
    el("button", { type: "button", onclick: () => { toggle(false); visit(); } }, "Revoir la visite guidée"));
  const place = el("div", { class: "display" }, button, panel);

  function toggle(open) {
    panel.hidden = !open;
    button.setAttribute("aria-expanded", String(open));
  }
  document.addEventListener("pointerdown", ({ target }) => place.contains(target) || toggle(false));
  place.addEventListener("focusout", ({ relatedTarget }) => {
    if (relatedTarget && !place.contains(relatedTarget)) toggle(false);
  });
  place.addEventListener("keydown", (event) => {
    // Les flèches choisissent ici un réglage : elles ne tournent pas aussi les pages de la notice.
    event.stopPropagation();
    if (event.key !== "Escape" || panel.hidden) return;
    toggle(false);
    button.focus();
  });
  return place;
}

system.addEventListener("change", () => root.dataset.theme || window.dispatchEvent(new Event(THEME)));
window.addEventListener("resize", fit);
fit();
