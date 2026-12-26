// Mes projets : tous les modèles, et la prochaine chose à faire pour chacun.
import "./library.css";
import { createJourney, loadLibrary, markBuilt, pictureUrl } from "../api.js";
import { el, plural } from "../dom.js";
import { go } from "../router.js";

const STAGES = {
  empty: "Vide",
  model: "À préparer",
  plates: "À découper",
  to_approve: "À valider",
  ready: "Prêt à imprimer",
  printing: "Impression commencée",
  printed: "Imprimé",
  built: "Monté",
};
const FILTERS = [
  ["Tous", () => true],
  ["À préparer", (p) => ["empty", "model", "plates"].includes(p.stage)],
  ["À valider", (p) => p.stage === "to_approve"],
  ["À imprimer", (p) => ["ready", "printing"].includes(p.stage)],
  ["Imprimés", (p) => p.stage === "printed"],
  ["Montés", (p) => p.stage === "built"],
];

let root;
let projects = [];
let filter = 0;
let query = "";

const modelLink = (project, mode = "model") =>
  `#modele/${encodeURIComponent(`${project.id}/${project.version}/${mode}`)}`;

function facts(project) {
  const { plates } = project;
  if (project.problem) return project.problem;
  if (project.stage === "empty") return "Pas encore de modèle";
  const rows = [project.shape ? "Forme lisse" : plural(project.bricks, "pièce")];
  if (plates) {
    rows.push(
      plates.printed
        ? `${plates.printed} sur ${plural(plates.count, "plateau", "plateaux")} ${plates.printed > 1 ? "imprimés" : "imprimé"}`
        : plural(plates.count, "plateau", "plateaux"),
    );
    if (plates.printed && plates.simulated) rows.push("impression simulée");
  }
  return rows.join(", ");
}

// La seule action mise en avant : la prochaine étape du projet.
function nextAction(project, reload) {
  const { stage, plates } = project;
  if (project.journey && ["empty", "model", "plates"].includes(stage)) {
    return el("a", { class: "button", href: `#parcours/${project.journey}` }, "Reprendre");
  }
  if (project.shape && stage === "model") return shapeLink(project);
  if (stage === "model" || stage === "plates") {
    return el("button", {
      type: "button",
      onclick: async ({ target }) => {
        target.disabled = true;
        try {
          go("parcours", (await createJourney({ source: "project", title: project.id })).id);
        } catch (error) {
          target.replaceWith(el("p", { class: "error", role: "alert" }, error.message));
        }
      },
    }, stage === "model" ? "Préparer la notice et les plateaux" : "Découper les plateaux");
  }
  if (["to_approve", "ready", "printing"].includes(stage)) {
    const label = { to_approve: "Valider", ready: "Voir", printing: "Continuer avec" }[stage];
    return el("a", { class: "button", href: modelLink(project, `plates/${plates.next}`) }, `${label} le plateau ${plates.next}`);
  }
  if (!project.shape && (stage === "printed" || stage === "built")) {
    return el("button", {
      type: "button",
      onclick: async ({ target }) => {
        target.disabled = true;
        await markBuilt(project.id, stage === "printed").catch(() => {});
        reload();
      },
    }, stage === "printed" ? "Je l'ai monté" : "Pas encore monté");
  }
  return null;
}

const shapeLink = (project) =>
  el("a", { class: "button", href: modelLink(project) }, "Imprimer ou passer en briques");

export function card(project, reload) {
  const shown = project.version > 0;
  const image = shown
    ? el("img", {
        loading: "lazy", alt: "", src: pictureUrl(project.id, project.version),
        onerror: (event) => event.target.remove(),
      })
    : null;
  const [notice] = project.notice?.urls ?? [];
  return el(
    "li",
    { class: "box project", "data-stage": project.stage },
    el(shown ? "a" : "div", { class: "view", href: shown ? modelLink(project) : null },
      el("span", { class: "frame" }, image),
      el("strong", {}, project.name)),
    el("p", { class: "stage" }, STAGES[project.stage] ?? "Illisible"),
    el("p", { class: project.problem ? "error" : "note" }, facts(project)),
    el("div", { class: "row actions" }, nextAction(project, reload),
      notice ? el("a", { href: notice, target: "_blank", rel: "noopener" }, "Notice") : null),
  );
}

function draw() {
  const wanted = query.toLowerCase();
  // Les formes lisses ont leur onglet.
  const mine = projects.filter((p) => !p.calibration && !p.shape);
  const shown = mine.filter((p) => FILTERS[filter][1](p) && p.name.toLowerCase().includes(wanted));
  const calibration = projects.filter((p) => p.calibration && !wanted && filter === 0);
  root.querySelector(".filters").replaceChildren(
    ...FILTERS.map(([label, test], rank) => {
      const total = mine.filter(test).length;
      return total || rank === 0
        ? el("button", { type: "button", "aria-pressed": String(rank === filter), onclick: () => { filter = rank; draw(); } }, `${label} (${total})`)
        : null;
    }).filter(Boolean),
  );
  root.querySelector(".results").replaceChildren(
    shown.length
      ? el("ul", { class: "shelf" }, shown.map((p) => card(p, refresh)))
      : el("p", {}, mine.length ? "Aucun projet ne correspond. " : "Pas encore de projet. ",
          mine.length ? null : el("a", { href: "#accueil" }, "Commencer le premier")),
    ...(calibration.length
      ? [el("h2", {}, "Calibration"), el("ul", { class: "shelf" }, calibration.map((p) => card(p, refresh)))]
      : []),
  );
}

async function refresh() {
  try {
    projects = await loadLibrary();
    if (!projects.some((p) => FILTERS[filter][1](p))) filter = 0;
    draw();
  } catch (error) {
    root.querySelector(".results").replaceChildren(el("p", { class: "error" }, error.message));
  }
}

export default {
  id: "projets",
  label: "Mes projets",
  mount(element) {
    root = element;
    root.append(
      el("div", { class: "wide" },
        el("div", { class: "row title" }, el("h1", {}, "Mes projets"),
          el("input", { type: "search", "aria-label": "Chercher un projet", placeholder: "Chercher", oninput: ({ target }) => { query = target.value; draw(); } })),
        el("div", { class: "row filters", role: "group", "aria-label": "État" }),
        el("div", { class: "results stack" })),
    );
  },
  show: refresh,
};
