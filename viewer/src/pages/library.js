// Mes projets : tous les modèles, et la prochaine chose à faire pour chacun.
import "./library.css";
import { createJourney, emptyTrash, eraseProject, loadLibrary, loadTrash, markBuilt, pictureUrl } from "../api.js";
import { scene } from "../bricks.js";
import { ago, el, plural } from "../dom.js";
import { go, isShown } from "../router.js";
import { editTags, plain, tagList, tagsOf } from "../tags.js";
import { bringBack, sure, tell, trashButton } from "../trash.js";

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
let projects = null;
let trash = [];
let timer = 0;
let drawn = "";
//: Une préparation en cours avance toute seule à l'écran.
export const WATCH_MS = 5000;
let filter = 0;
let query = "";
let tag = null;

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
    return el("a", { class: "button", href: `#parcours/${project.journey}` }, project.preparing ? "Suivre" : "Reprendre");
  }
  if (project.shape && stage === "model") return shapeLink(project);
  if (stage === "model" || stage === "plates") {
    return el("button", {
      type: "button",
      title: stage === "model" ? "Écrit la notice et range les pièces sur des plateaux" : null,
      onclick: async ({ target }) => {
        target.disabled = true;
        try {
          go("parcours", (await createJourney({ source: "project", title: project.id })).id);
        } catch (error) {
          target.replaceWith(el("p", { class: "error", role: "alert" }, error.message));
        }
      },
    }, stage === "model" ? "Tout préparer" : "Découper les plateaux");
  }
  if (["to_approve", "ready", "printing"].includes(stage)) {
    return el("a", { class: "button", href: modelLink(project, `plates/${plates.next}`) }, `Voir le plateau ${plates.next}`);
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

// Tous les mots cherchés, dans le nom ou les étiquettes.
function matches(project) {
  const text = plain([project.name, ...project.tags].join(" "));
  return plain(query).split(/\s+/).every((word) => text.includes(word));
}

async function changeTags(project, reload) {
  const known = tagsOf(await loadLibrary().catch(() => [project]));
  editTags(project, known, reload);
}

const shapeLink = (project) =>
  el("a", { class: "button", href: modelLink(project) }, "Voir la forme");

export function card(project, reload) {
  const shown = project.version > 0;
  const image = shown
    ? el("img", {
        loading: "lazy", alt: "", src: pictureUrl(project.id, project.version),
        onerror: (event) => event.target.remove(),
      })
    : el("span", { class: "none" }, scene("idea"));
  const [notice] = project.notice?.urls ?? [];
  return el(
    "li",
    { class: "box project", "data-stage": project.preparing ? "preparing" : project.stage },
    el(shown ? "a" : "div", { class: "view", href: shown ? modelLink(project) : null },
      el("span", { class: "frame" }, image),
      el("strong", {}, project.name)),
    el("p", { class: "stage" }, project.preparing ? "En préparation" : (STAGES[project.stage] ?? "Illisible")),
    el("p", { class: project.problem ? "error" : "note" }, facts(project)),
    tagList(project.tags, el("button", {
      type: "button", "aria-label": `Étiquettes de ${project.name}`, onclick: () => changeTags(project, reload),
    }, project.tags.length ? "Changer" : "Étiqueter")),
    el("div", { class: "row actions" }, nextAction(project, reload),
      notice ? el("a", { href: notice, target: "_blank", rel: "noopener" }, "Notice") : null,
      shown ? el("a", { href: `#vitrine/${encodeURIComponent(project.id)}` }, "Vitrine") : null),
    trashButton(project, reload),
  );
}

// Corbeille : repliée en bas de page, sauf si on l'a ouverte.
function trashBox() {
  if (!trash.length) return null;
  const erase = async (title, text, work) => {
    if (!(await sure(title, text, "Effacer pour de bon"))) return;
    await work().catch((error) => tell(`${error.message}.`));
    refresh();
  };
  const open = root.querySelector(".trash")?.open ?? false;
  return el("details", { class: "trash", open },
    el("summary", {}, `Corbeille (${trash.length})`),
    el("ul", { class: "box" }, trash.map((project) =>
      el("li", {},
        el("strong", {}, project.name),
        el("span", { class: "note" }, `supprimé ${ago(project.trashed_at)}`),
        el("button", { type: "button", onclick: () => bringBack(project, refresh) }, "Rétablir"),
        el("button", { type: "button", onclick: () =>
          erase(`Effacer « ${project.name} » ?`, "Le modèle, la notice et les plateaux seront perdus.", () => eraseProject(project.id)) }, "Effacer")))),
    trash.length > 1
      ? el("button", { type: "button", onclick: () =>
          erase("Vider la corbeille ?", `${plural(trash.length, "projet")} seront perdus, avec leurs notices et leurs plateaux.`, emptyTrash) }, "Vider la corbeille")
      : null);
}

function draw() {
  if (!projects) return;
  // Les formes lisses ont leur onglet.
  const mine = projects.filter((p) => !p.calibration && !p.shape);
  const tags = tagsOf(mine);
  if (!tags.includes(tag)) tag = null;
  const shown = mine.filter((p) => FILTERS[filter][1](p) && (!tag || p.tags.includes(tag)) && matches(p));
  const calibration = projects.filter((p) => p.calibration && !query.trim() && !tag && filter === 0);
  root.querySelector(".filters").replaceChildren(
    ...FILTERS.map(([label, test], rank) => {
      const total = mine.filter(test).length;
      return total || rank === 0
        ? el("button", { type: "button", "aria-pressed": String(rank === filter), onclick: () => { filter = rank; draw(); } }, `${label} (${total})`)
        : null;
    }).filter(Boolean),
  );
  const labels = root.querySelector(".labels");
  labels.hidden = !tags.length;
  labels.replaceChildren(...tags.map((name) =>
    el("button", { type: "button", class: "tag", "aria-pressed": String(name === tag), onclick: () => { tag = name === tag ? null : name; draw(); } }, name)));
  root.querySelector(".results").replaceChildren(
    shown.length
      ? el("ul", { class: "shelf" }, shown.map((p) => card(p, refresh)))
      : el("p", {}, mine.length ? "Aucun projet ne correspond. " : "Pas encore de projet. ",
          mine.length ? null : el("a", { href: "#accueil" }, "Commencer le premier")),
    ...(calibration.length
      ? [el("h2", {}, "Calibration"), el("ul", { class: "shelf" }, calibration.map((p) => card(p, refresh)))]
      : []),
    trashBox() ?? "",
  );
}

async function refresh() {
  clearTimeout(timer);
  try {
    [projects, trash] = await Promise.all([loadLibrary(), loadTrash()]);
    if (projects.some((p) => p.preparing) && isShown("projets")) timer = setTimeout(refresh, WATCH_MS);
    const now = JSON.stringify([projects, trash]);
    if (now === drawn) return;
    drawn = now;
    if (!projects.some((p) => FILTERS[filter][1](p))) filter = 0;
    draw();
  } catch (error) {
    drawn = "";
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
          el("a", { href: "#statistiques" }, "Statistiques"),
          el("a", { class: "button primary", href: "#accueil" }, "Nouveau projet"),
          el("input", { type: "search", "aria-label": "Chercher un projet", placeholder: "Nom ou étiquette", oninput: ({ target }) => { query = target.value; draw(); } })),
        el("div", { class: "row filters", role: "group", "aria-label": "État" }),
        el("div", { class: "row filters labels", role: "group", "aria-label": "Étiquettes", hidden: true }),
        el("div", { class: "results stack" }, el("p", { class: "note" }, "Ouverture de tes projets…"))),
    );
  },
  keepsPlace: true,
  show: refresh,
  hide: () => clearTimeout(timer),
};
