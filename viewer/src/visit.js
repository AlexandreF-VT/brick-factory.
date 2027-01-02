// Visite guidée : à la première ouverture de l'accueil, puis à la demande. Elle se lit comme
// la notice : un gros numéro, une chose par étape, et une petite maison qui monte avec elle.
import "./visit.css";
import { build } from "./bricks.js";
import { el } from "./dom.js";

const KEY = "visite";
const [GAP, MARGIN] = [13, 5]; // px : entre la fiche et ce qu'elle montre, et autour de lui

const page = (id) => `#nav a[href="#${id}"]`;

// [ce qui est montré, titre, texte]
const STEPS = [
  [".choices", "Pars de ce que tu as",
    "Un set, une photo, une idée ou un fichier 3D. L'app en fait un modèle en briques, sa notice et ses plateaux à imprimer."],
  [".fun", "Ou amuse-toi",
    "Un portrait en mosaïque, une minifig à ton goût, ou un set géant dont l'app calcule la solidité. Et sur la page Modèle, tu changes les couleurs ou tu le fais bouger."],
  [page("projets"), "Retrouve tes projets",
    "Chaque carte dit ce qui reste à faire, avec tes étiquettes et sa vitrine à partager. La poubelle met un projet à la corbeille, et tu peux l'en ressortir."],
  [page("sets"), "Cherche un set LEGO",
    "Tous les sets sont là, avec leur photo et leur notice quand elle existe."],
  [page("formes"), "Imprime sans briques",
    "Une forme lisse, d'un seul tenant, quand tu ne veux pas la construire."],
  [page("modele"), "Regarde avant d'imprimer",
    "Tourne le modèle, feuillette la notice en 3D, puis valide chaque plateau avec ton code. Sans lui, rien ne s'imprime."],
  [page("imprimante"), "Suis l'impression",
    "L'imprimante, la file des plateaux et tes bobines. Juste à côté, Calibration règle l'emboîtement des briques."],
  [page("depannage"), "Un souci ?",
    "Cette page dit ce qui manque et comment le réparer."],
  ["#display-open", "Mets l'app à ta vue",
    "Mode sombre, taille du texte, et cette visite quand tu veux la revoir."],
];

let box = null;

function seen() {
  try {
    return localStorage.getItem(KEY) !== null;
  } catch {
    return true; // sans mémoire, elle reviendrait à chaque ouverture
  }
}

function remember() {
  try {
    localStorage.setItem(KEY, "vue");
  } catch {
    // Rien à retenir ici.
  }
}

export function startVisit() {
  if (box) return;
  const steps = STEPS.filter(([target]) => document.querySelector(target));
  let index = 0;

  const light = el("div", { class: "visit-light" });
  const card = el("div", { class: "visit-card" });
  const close = () => {
    remember();
    box.close();
  };
  const turn = (move) => {
    if (index + move >= steps.length) return close();
    index = Math.max(0, index + move);
    draw();
  };

  function place() {
    const target = document.querySelector(steps[index][0]);
    target.scrollIntoView({ block: "nearest" });
    const { left, top, right, bottom, width } = target.getBoundingClientRect();
    const spot = { left: left - MARGIN, top: top - MARGIN, width: width + 2 * MARGIN, height: bottom - top + 2 * MARGIN };
    for (const [name, value] of Object.entries(spot)) light.style[name] = `${value}px`;
    // Dessous s'il y a la place, sinon dessus, sinon le plus bas possible dans la fenêtre.
    const inside = (value, room) => Math.max(GAP, Math.min(value, room - GAP));
    card.style.left = `${inside((left + right - card.offsetWidth) / 2, window.innerWidth - card.offsetWidth)}px`;
    const above = top - MARGIN - GAP - card.offsetHeight;
    const below = bottom + MARGIN + GAP;
    const fits = below + card.offsetHeight + GAP <= window.innerHeight;
    card.style.top = `${inside(!fits && above >= GAP ? above : below, window.innerHeight - card.offsetHeight)}px`;
  }

  function draw() {
    const [, title, text] = steps[index];
    const last = index === steps.length - 1;
    const next = el("button", { type: "button", class: "primary", onclick: () => turn(1) }, last ? "Terminer" : "Suivant");
    card.replaceChildren(
      el("div", { class: "visit-page" },
        el("span", { class: "visit-rank", "aria-hidden": "true" }, String(index + 1)),
        el("div", { class: "visit-text", "aria-live": "polite" },
          el("h2", {}, title), el("p", {}, text)),
        build("visit", index + 1)),
      el("div", { class: "row" },
        el("span", { class: "visit-count" }, `Étape ${index + 1} sur ${steps.length}`),
        last ? null : el("button", { type: "button", onclick: close }, "Passer la visite"),
        index ? el("button", { type: "button", onclick: () => turn(-1) }, "Précédent") : null,
        next));
    place();
    next.focus();
  }

  box = el("dialog", {
    class: "visit", "aria-label": "Visite guidée",
    oncancel: remember,
    onclose: () => {
      window.removeEventListener("resize", place);
      window.removeEventListener("hashchange", leave);
      box.remove();
      box = null;
    },
    onkeydown: ({ key }) => {
      const move = { ArrowLeft: -1, ArrowRight: 1 }[key];
      if (move && index + move < steps.length) turn(move);
    },
  }, light, card);
  // Claude vient d'ouvrir un modèle : lui laisser la place, la visite reviendra à l'accueil.
  const leave = () => box.close();
  window.addEventListener("resize", place);
  window.addEventListener("hashchange", leave);
  document.body.append(box);
  box.showModal();
  draw();
}

export const firstVisit = () => seen() || startVisit();
