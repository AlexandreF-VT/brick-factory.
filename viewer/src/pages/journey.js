// Un parcours, présenté comme une page de notice : des étapes numérotées, l'une après l'autre.
import "./journey.css";
import { answerJourney, forgetJourney, loadJourney, loadLibrary, pictureUrl } from "../api.js";
import { copy, count, el, sentence } from "../dom.js";
import { go } from "../router.js";
import { printFields, readPrint } from "../shape-form.js";
import { sizeField } from "./new.js";

const NAMES = {
  object: ["Voir l'objet en 3D", "Un service en ligne reconstruit l'objet à partir de la photo."],
  model: ["Le construire en briques", "Le modèle 3D, pièce par pièce."],
  notice: ["Écrire la notice", "Un PDF à imprimer, et les étapes en 3D."],
  plates: ["Ranger les pièces sur les plateaux", "Une couleur par plateau."],
  slice: ["Découper les plateaux", "Bambu Studio calcule la durée et le poids."],
};
const DRAWING = {
  idea: ["Dessiner la forme avec Claude", "Il pose ses questions, puis dessine l'objet en 3D."],
  file: ["Regarder la forme", "Le fichier, prêt à imprimer."],
};
const SHAPE_PLATE = ["Poser la forme sur le plateau", "D'un seul bloc, d'une seule couleur."];
const SET_MODEL = ["Trouver le modèle 3D", "Ses pièces sont comparées à celles de la boîte."];

let root;
let id = null;
let timer = 0;
let drawn = "";

export const currentStep = (journey) => {
  const rank = journey.steps.findIndex((s) => s.state !== "done" && s.state !== "skipped");
  return rank < 0 ? journey.steps.length - 1 : rank;
};

function nameOf(journey, step) {
  if (step.key === "model" && journey.source === "set") return SET_MODEL;
  if (step.key === "object" && journey.shape) return DRAWING[journey.source];
  if (step.key === "plates" && journey.goal === "shape") return SHAPE_PLATE;
  return NAMES[step.key];
}

export function progressText(journey) {
  const step = journey.steps[currentStep(journey)];
  if (journey.ask) {
    return { object: "Regarde l'objet en 3D.", model: "Regarde le modèle.", claude: "À demander à Claude." }[journey.ask];
  }
  return journey.state === "failed" ? step.detail : `${nameOf(journey, step)[0]}…`;
}

// Un bouton qui répond au parcours ; l'erreur éventuelle s'affiche sous les boutons.
function action(label, work, main = false) {
  return el("button", {
    type: "button",
    class: main ? "primary" : null,
    onclick: async (event) => {
      const panel = event.target.closest(".step, .ending");
      event.target.disabled = true;
      try {
        await work(panel);
        await refresh();
      } catch (error) {
        panel.querySelector(".error")?.remove();
        panel.querySelector(".step-body, .links").append(el("p", { class: "error", role: "alert" }, error.message));
      }
      event.target.disabled = false;
    },
  }, label);
}

const modelLink = (journey, mode = "model") =>
  `#modele/${encodeURIComponent(`${journey.project}/${journey.version}/${mode}`)}`;

const picture = (journey) =>
  el("img", {
    class: "shot", alt: `Le modèle ${journey.title}`,
    src: pictureUrl(journey.project, journey.version),
    onerror: (event) => event.target.remove(),
  });

function question(journey) {
  const answer = (name, options) => answerJourney(journey.id, name, options);
  if (journey.drawing) return drawingQuestion(journey, answer);
  if (journey.ask === "object") {
    return [
      el("p", {}, "Est-ce bien ton objet ? Regarde surtout la forme : les couleurs se corrigent plus tard."),
      el("img", { class: "shot object", alt: "L'objet vu sous quatre angles", src: `/api/journeys/${journey.id}/object.png?${Date.now()}` }),
      el("div", { class: "row" }, action("Oui, continuer", () => answer("next"), true), action("Essayer une autre variante", () => answer("redo"))),
    ];
  }
  if (journey.ask === "claude") {
    return [
      el("p", {}, "Ouvre l'app Claude, colle cette demande dans une nouvelle conversation, et envoie-la. Il te posera d'abord quelques questions. Cette page continue toute seule dès que la forme est dessinée."),
      el("blockquote", {}, journey.request),
      el("div", { class: "row" }, el("button", {
        type: "button", class: "primary",
        onclick: async ({ target }) => (target.textContent = (await copy(journey.request)) ? "Demande copiée" : "Copie refusée : sélectionne le texte"),
      }, "Copier la demande")),
    ];
  }
  const shaped = !journey.shape;
  return [
    el("p", {}, "Le modèle te convient ? Les étapes suivantes prennent quelques minutes."),
    picture(journey),
    el("div", { class: "row" },
      action("Oui, faire la notice et les plateaux", () => answer("next"), true),
      el("a", { class: "button", href: modelLink(journey) }, "Tourner autour en 3D"),
      shaped ? action("Il est couché : le redresser", () => answer("redo", { stand_up: true })) : null),
    shaped
      ? el("details", {}, el("summary", {}, "Changer la taille"), sizeField(journey.size),
          action("Refaire à cette taille", (panel) => answer("redo", { size: Number(panel.querySelector("[name=size]:checked")?.value ?? journey.size) })))
      : el("details", {}, el("summary", {}, "Changer la taille"), sizeField(journey.size),
          action("Refaire à cette taille", (panel) => answer("redo", { size: Number(panel.querySelector("[name=size]:checked").value) }))),
    shaped ? null : el("p", { class: "note" }, "Pour changer un détail, demande-le à Claude dans la même conversation, puis reviens ici."),
  ];
}

// La forme lisse : la bonne ? Puis la taille, en briques ou telle quelle.
function drawingQuestion(journey, answer) {
  const { drawing } = journey;
  const printing = journey.goal === "shape";
  return [
    el("p", {}, printing ? "Est-ce bien l'objet que tu veux imprimer ?" : "Est-ce bien ton objet ? Ce sont ses formes exactes, avant les briques."),
    el("img", { class: "shot object", alt: "La forme vue sous quatre angles", src: `/api/journeys/${journey.id}/object.png?v=${drawing.version}` }),
    drawing.warnings.length ? el("ul", { class: "error" }, drawing.warnings.map((text) => el("li", {}, `${sentence(text)}.`))) : null,
    printing ? printFields(drawing) : sizeField(journey.size),
    el("div", { class: "row" },
      action(printing ? "Oui, préparer l'impression" : "Oui, passer en briques", (panel) =>
        answer("next", printing ? readPrint(panel) : { size: Number(panel.querySelector("[name=size]:checked").value) }), true),
      el("a", { class: "button", href: `#modele/${encodeURIComponent(`${drawing.project}/${drawing.version}`)}` }, "Tourner autour en 3D"),
      journey.source === "file" ? action("Il est couché : le redresser", () => answer("redo", { stand_up: true })) : null),
    journey.source === "idea"
      ? el("p", { class: "note" }, "Pour la corriger, demande-le à Claude dans la même conversation : la nouvelle version s'affichera ici.")
      : null,
  ].filter(Boolean);
}

function stepRow(journey, step, rank) {
  const [title, text] = nameOf(journey, step);
  const body = [];
  if (step.state === "running" || (step.state === "todo" && rank === currentStep(journey))) {
    body.push(el("p", {}, `${sentence(step.detail) || "Ça commence"}…`));
    const bar = el("progress", { "aria-label": title });
    if (step.total) [bar.max, bar.value] = [step.total, step.done];
    body.push(bar);
    if (step.total) body.push(el("p", { class: "note" }, `${count(step.done)} sur ${count(step.total)}`));
  } else if (step.state === "waiting") {
    if (step.detail) body.push(el("p", { class: "note" }, `${step.detail}.`));
    body.push(...question(journey));
  } else if (step.state === "failed") {
    body.push(el("p", { class: "error" }, step.detail));
    body.push(el("div", { class: "row" }, action("Réessayer", () => answerJourney(journey.id, "retry"), true),
      el("a", { href: "#depannage" }, "Dépannage")));
  } else {
    body.push(el("p", { class: "note" }, step.detail ? `${sentence(step.detail)}.` : text));
  }
  return el("li", { class: "step", "data-state": step.state },
    el("span", { class: "rank" }, String(rank + 1)),
    el("div", { class: "step-body" }, el("h2", {}, title), ...body));
}

async function ending(journey) {
  const project = (await loadLibrary()).find((p) => p.id === journey.project);
  const links = [
    el("a", { class: "button primary", href: modelLink(journey, "plates/1") }, "Voir et valider les plateaux"),
    el("a", { class: "button", href: modelLink(journey) }, "Voir le modèle"),
  ];
  const booklets = project?.notice?.urls ?? [];
  booklets.forEach((url, rank) =>
    links.push(el("a", { class: "button", href: url, target: "_blank", rel: "noopener" },
      booklets.length > 1 ? `Notice, livret ${rank + 1}` : "Ouvrir la notice")));
  return el("section", { class: "ending box" },
    journey.version ? picture(journey) : null,
    el("div", { class: "stack" }, el("h2", {}, "Tout est prêt"),
      el("p", {}, "Rien n'est imprimé : chaque plateau attend ta validation, avec ton code."),
      el("div", { class: "row links" }, links)));
}

async function draw(journey) {
  const done = journey.state === "done";
  const last = done ? await ending(journey) : null;
  const [home, place] = journey.goal === "shape" ? ["formes", "Formes 3D"] : ["projets", "Mes projets"];
  root.replaceChildren(
    el("div", { class: "wide journey" },
      el("a", { class: "back", href: `#${home}` }, place),
      el("div", { class: "row title" }, el("h1", {}, journey.title),
        done || ["failed", "waiting"].includes(journey.state)
          ? el("button", {
              type: "button", title: `Ce qui est déjà fait reste dans ${place}`,
              onclick: async () => { await forgetJourney(journey.id).catch(() => {}); go(home); },
            }, done ? "Terminé" : "Abandonner la préparation")
          : null),
      last,
      el("ol", { class: "steps-list" }, journey.steps.map((step, rank) => stepRow(journey, step, rank))),
      ["running", "todo"].includes(journey.state)
        ? el("p", { class: "note" }, "Tu peux fermer cette page : le travail continue.")
        : null),
  );
}

async function refresh() {
  clearTimeout(timer);
  const mine = id;
  try {
    const journey = await loadJourney(mine);
    if (mine !== id) return;
    // Redessiner seulement ce qui a changé : ni saut de page, ni choix perdu.
    const now = JSON.stringify(journey);
    if (now !== drawn) {
      drawn = now;
      await draw(journey);
    }
    if (journey.state === "done" || (journey.state === "waiting" && journey.ask !== "claude")) return;
    if (journey.state === "failed") return;
  } catch (error) {
    if (mine !== id) return;
    drawn = "";
    root.replaceChildren(el("div", { class: "wide" }, el("p", { class: "error" }, sentence(error.message)), el("a", { href: "#accueil" }, "Revenir à l'accueil")));
    return;
  }
  timer = setTimeout(refresh, 1500);
}

export default {
  id: "parcours",
  label: null,
  parent: "projets",
  mount: (element) => (root = element),
  show(argument) {
    if (argument !== id) root.replaceChildren();
    id = argument;
    drawn = "";
    refresh();
  },
  hide() {
    clearTimeout(timer);
    id = null;
  },
};
