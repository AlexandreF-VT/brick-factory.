// Formes 3D : des objets lisses, à imprimer tels quels ou à passer en briques.
import "./home.css";
import "../shape-form.css";
import { listJourneys, loadLibrary } from "../api.js";
import { scene } from "../bricks.js";
import { el } from "../dom.js";
import { journeyRow } from "./home.js";
import { card } from "./library.js";

const CHOICES = [
  ["forme-idee", "idea", "Une idée", "Claude te questionne, puis la dessine."],
  ["forme-fichier", "file", "Un fichier 3D", "Un scan KIRI Engine, un STL, un GLB…"],
];

let body;

async function refresh() {
  try {
    const [journeys, projects] = await Promise.all([listJourneys(), loadLibrary()]);
    const open = journeys.filter((j) => j.goal === "shape" && j.state !== "done");
    const shapes = projects.filter((p) => p.shape);
    body.replaceChildren(
      ...[
        open.length &&
          el("section", { class: "stack" }, el("h2", {}, "À reprendre"),
            el("ul", { class: "resumes" }, open.map(journeyRow))),
        el("section", { class: "stack" }, el("h2", {}, "Mes formes"),
          shapes.length
            ? el("ul", { class: "shelf" }, shapes.map((p) => card(p, refresh)))
            : el("p", {}, "Pas encore de forme. Commence par une idée ou un fichier.")),
      ].filter(Boolean),
    );
  } catch (error) {
    body.replaceChildren(el("p", { class: "error" }, error.message));
  }
}

export default {
  id: "formes",
  label: "Formes 3D",
  mount(root) {
    body = el("div", { class: "later" });
    root.append(
      el("div", { class: "wide" },
        el("div", { class: "stack" }, el("h1", {}, "Imprimer un objet sans briques"),
          el("p", {}, "La forme s'imprime d'un seul bloc et d'une seule couleur. Tu peux aussi la passer en briques plus tard.")),
        el("ul", { class: "choices two" },
          CHOICES.map(([id, drawing, title, text]) =>
            el("li", {}, el("a", { class: "box", href: `#nouveau/${id}` }, scene(drawing),
              el("span", { class: "about" }, el("strong", {}, title), el("span", { class: "note" }, text)))))),
        body),
    );
  },
  show: refresh,
};
