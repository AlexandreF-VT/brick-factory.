// Accueil : quatre façons de commencer, puis ce qui attend et les derniers projets.
import "./home.css";
import "../shape-form.css";
import { listJourneys, loadHelp, loadLibrary } from "../api.js";
import { scene } from "../bricks.js";
import { el } from "../dom.js";
import { currentStep, progressText } from "./journey.js";
import { isShown } from "../router.js";
import { firstVisit } from "../visit.js";
import { card, WATCH_MS } from "./library.js";

const CHOICES = [
  ["set", "Un set LEGO", "Tu as son numéro ou son nom."],
  ["photo", "Un objet en photo", "Une seule bonne photo suffit."],
  ["idea", "Une idée", "Claude te questionne, puis la dessine."],
  ["file", "Un fichier 3D", "Scan, STL, GLB…"],
];

const FUN = [
  ["mosaique", "mosaic", "Une mosaïque", "Un portrait en petits plots ronds."],
  ["minifig", "minifig", "Une minifig", "Coiffure, visage, tenue, accessoire."],
  ["geant", "giant", "Un set géant", "Jusqu'à 10 m, avec sa solidité."],
];

let body;
let timer = 0;
let drawn = "";

export function journeyRow(journey) {
  return el(
    "li",
    {},
    el(
      "a",
      { class: "box resume", href: `#parcours/${journey.id}`, "data-state": journey.state },
      el("strong", {}, journey.title),
      el("span", {}, `Étape ${currentStep(journey) + 1} sur ${journey.steps.length}`),
      el("span", { class: "note" }, progressText(journey)),
    ),
  );
}

async function refresh() {
  clearTimeout(timer);
  const [journeys, projects, help] = await Promise.all(
    [listJourneys(), loadLibrary(), loadHelp()].map((one) => one.catch(() => null)),
  );
  const open = (journeys ?? []).filter((j) => j.state !== "done");
  const recent = (projects ?? []).filter((p) => p.version > 0 && !p.calibration).slice(0, 5);
  const blocked = (help?.topics ?? []).filter((t) => t.state === "blocked");
  const moving = projects?.some((p) => p.preparing) || open.some((j) => ["running", "todo"].includes(j.state));
  if (moving && isShown("accueil")) timer = setTimeout(refresh, WATCH_MS);
  const now = JSON.stringify([open, recent, blocked]);
  if (now === drawn) return;
  drawn = now;
  body.replaceChildren(
    ...[
      blocked.length &&
        el(
          "p",
          { class: "notice" },
          `À régler avant d'aller au bout : ${blocked.map((t) => t.title).join(", ")}. `,
          el("a", { href: "#depannage" }, "Voir comment faire"),
        ),
      open.length &&
        el("section", { class: "stack" }, el("h2", {}, "À reprendre"),
          el("ul", { class: "resumes" }, open.map(journeyRow))),
      recent.length &&
        el("section", { class: "stack" },
          el("div", { class: "row title" }, el("h2", {}, "Derniers projets"), el("a", { href: "#projets" }, "Tous mes projets")),
          el("ul", { class: "shelf" }, recent.map((p) => card(p, refresh)))),
    ].filter(Boolean),
  );
}

export default {
  id: "accueil",
  label: "Accueil",
  mount(root) {
    body = el("div", { class: "later" });
    root.append(
      el(
        "div",
        { class: "wide" },
        el("h1", {}, "Que veux-tu construire ?"),
        el(
          "ul",
          { class: "choices" },
          CHOICES.map(([id, title, text]) =>
            el("li", { class: `choice-${id}` }, el("a", { class: "box", href: `#nouveau/${id}` }, scene(id),
              el("span", { class: "about" }, el("strong", {}, title), el("span", { class: "note" }, text)))),
          ),
        ),
        el(
          "ul",
          { class: "choices three fun" },
          FUN.map(([page, drawing, title, text]) =>
            el("li", {}, el("a", { class: "box", href: `#${page}` }, scene(drawing),
              el("span", { class: "about" }, el("strong", {}, title), el("span", { class: "note" }, text)))),
          ),
        ),
        body,
      ),
    );
  },
  show() {
    refresh();
    firstVisit();
  },
  hide: () => clearTimeout(timer),
};
