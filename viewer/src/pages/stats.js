// Statistiques : pièces imprimées, filament et heures. Le simulé n'est jamais mêlé au réel.
import "./stats.css";
import { loadStatistics } from "../api.js";
import { count, duration, el, plural, sentence } from "../dom.js";

const month = new Intl.DateTimeFormat("fr-FR", { month: "short", year: "2-digit" });
const longMonth = new Intl.DateTimeFormat("fr-FR", { month: "long", year: "numeric" });
const decimal = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 2 });

const weight = (grams) => (grams >= 1000 ? `${decimal.format(grams / 1000)} kg` : `${count(Math.round(grams))} g`);
const time = (seconds) => (seconds ? duration(seconds) : "0 h");

const MEASURES = {
  pieces: ["Pièces", count],
  grams: ["Filament", weight],
  seconds: ["Heures", time],
};

let root;
let data;
let simulated = false;
let measure = "pieces";

const tile = (label, value) => el("div", {}, el("dt", {}, label), el("dd", {}, value));

const pressed = (label, on, onclick) =>
  el("button", { type: "button", "aria-pressed": String(on), onclick }, label);

// Barres verticales, une par mois. Seuls le plus haut et le dernier portent leur valeur.
function months(rows) {
  const [, format] = MEASURES[measure];
  const top = Math.max(...rows.map((row) => row[measure]), 1);
  const highest = rows.findIndex((row) => row[measure] === top);
  return el("ol", { class: "months" }, rows.map((row, rank) => {
    const [year, number] = row.month.split("-").map(Number);
    const day = new Date(year, number - 1, 1);
    const value = row[measure];
    const bar = el("span", { class: "bar" });
    bar.style.height = `${(value / top) * 100}%`;
    return el("li", { title: `${sentence(longMonth.format(day))} : ${format(value)}` },
      el("span", { class: "plot" },
        el("span", { class: rank === highest || rank === rows.length - 1 ? "value" : "value quiet" }, format(value)), bar),
      el("span", { class: "note" }, month.format(day)));
  }));
}

function ranking(rows, head) {
  const [, format] = MEASURES[measure];
  const top = Math.max(...rows.map((row) => row[measure]), 1);
  return el("ul", { class: "ranking" },
    [...rows].sort((a, b) => b[measure] - a[measure]).slice(0, 13).map((row) => {
      const bar = el("span", { class: "bar" });
      bar.style.width = `${(row[measure] / top) * 100}%`;
      return el("li", { title: `${row.name} : ${plural(row.pieces, "pièce")}, ${weight(row.grams)}, ${time(row.seconds)}` },
        el("span", { class: "who" }, head(row)), el("span", { class: "track" }, bar), el("span", { class: "amount" }, format(row[measure])));
    }));
}

function swatch(row) {
  const dot = el("span", { class: "dot" });
  dot.style.background = row.value;
  return [dot, sentence(row.name)];
}

function draw() {
  const { library, real } = data;
  const both = real.plates + real.failed > 0 && data.simulated.plates + data.simulated.failed > 0;
  const shown = simulated ? data.simulated : real;
  const plates = plural(shown.plates, "plateau réussi", "plateaux réussis");
  root.replaceChildren(el("div", { class: "wide" },
    el("a", { class: "back", href: "#projets" }, "Mes projets"),
    el("div", { class: "row title" }, el("h1", {}, "Statistiques"),
      both ? el("div", { class: "row filters", role: "group", "aria-label": "Impressions" },
        pressed("Réelles", !simulated, () => { simulated = false; draw(); }),
        pressed("Simulées", simulated, () => { simulated = true; draw(); })) : null),
    simulated ? el("p", { class: "notice" }, "Impressions simulées : rien n'a été réellement fabriqué.") : "",
    el("dl", { class: "tiles" },
      tile("Pièces imprimées", count(shown.pieces)),
      tile("Filament", weight(shown.grams)),
      tile("Temps d'impression", time(shown.seconds)),
      tile("Projets montés", `${count(library.built)} sur ${count(library.projects)}`)),
    el("p", { class: "note" }, [
      `${plates}${shown.failed ? `, ${plural(shown.failed, "raté")}` : ""}.`,
      `${plural(library.bricks, "brique")} dans tes modèles${library.shapes ? `, et ${plural(library.shapes, "forme lisse", "formes lisses")}` : ""}.`,
    ].join(" ")),
    ...(shown.plates + shown.failed
      ? [
          el("div", { class: "row filters", role: "group", "aria-label": "Compter en" },
            Object.entries(MEASURES).map(([key, [label]]) => pressed(label, key === measure, () => { measure = key; draw(); }))),
          el("section", { class: "stack" }, el("h2", {}, "Par mois"), months(shown.months)),
          el("div", { class: "halves" },
            el("section", { class: "stack" }, el("h2", {}, "Par projet"),
              ranking(shown.projects, (row) => row.id ? el("a", { href: `#vitrine/${encodeURIComponent(row.id)}` }, row.name) : row.name)),
            el("section", { class: "stack" }, el("h2", {}, "Par couleur"), ranking(shown.colors, swatch))),
        ]
      : [el("p", {}, "Les graphiques apparaîtront après ta première impression.")])));
}

export default {
  id: "statistiques",
  label: null,
  parent: "projets",
  mount(element) {
    root = element;
  },
  async show() {
    try {
      data = await loadStatistics();
      const none = (part) => part.plates + part.failed === 0;
      // Tant que rien de réel n'est imprimé, montrer le simulé, en le disant.
      if (none(data.real) && !none(data.simulated)) simulated = true;
      if (none(data.simulated)) simulated = false;
      draw();
    } catch (error) {
      root.replaceChildren(el("div", { class: "wide" }, el("p", { class: "error" }, sentence(error.message))));
    }
  },
};
