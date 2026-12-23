// Dépannage : ce qui manque, ce que cela empêche, et le bouton ou la ligne qui le répare.
import "./help.css";
import { loadHelp, startRepair } from "../api.js";
import { copy, el } from "../dom.js";

const REPAIRS = {
  ldraw: "Télécharger la bibliothèque",
  catalog: "Télécharger le catalogue",
  backup: "Sauvegarder maintenant",
  claude: "Brancher Claude",
};

let root;
let timer = 0;
let started = new Set(); // réparations demandées ici : leur échec mérite d'être montré

const copyButton = (label, text) =>
  el("button", { type: "button", onclick: async ({ target }) => (target.textContent = (await copy(text)) ? "Copié" : "Copie refusée") }, label);

function topicRow(topic) {
  const rows = [el("h3", {}, topic.title), el("p", {}, topic.effect)];
  if (topic.fix) rows.push(el("p", {}, topic.fix));
  if (topic.running) {
    rows.push(el("progress", { "aria-label": topic.title }), el("p", { class: "note" }, topic.log || "Ça commence…"));
  } else if (topic.repair) {
    if (started.has(topic.repair) && topic.log) {
      rows.push(el("p", { class: "error" }, `La réparation n'a pas marché : ${topic.log}`));
    }
    rows.push(el("div", { class: "row" }, el("button", {
      type: "button", class: "primary",
      onclick: async ({ target }) => {
        target.disabled = true;
        started.add(topic.repair);
        await startRepair(topic.repair).catch(() => {});
        refresh();
      },
    }, REPAIRS[topic.repair])));
  } else if (topic.command) {
    rows.push(el("div", { class: "row" }, el("code", {}, topic.command), copyButton("Copier la ligne", topic.command)));
  }
  if (topic.link) rows.push(el("p", {}, el("a", { href: topic.link, target: "_blank", rel: "noopener" }, "Ouvrir le site")));
  return el("li", { class: "box topic", "data-state": topic.state }, rows);
}

async function refresh() {
  clearTimeout(timer);
  let help;
  try {
    help = await loadHelp();
  } catch (error) {
    root.replaceChildren(el("div", { class: "wide" }, el("p", { class: "error" }, error.message)));
    return;
  }
  const by = (...states) => help.topics.filter((t) => states.includes(t.state));
  const [todo, optional, fine] = [by("blocked", "advised"), by("optional"), by("ok")];
  const blocked = by("blocked").length;
  root.replaceChildren(
    el("div", { class: "wide help" },
      el("div", { class: "row title" },
        el("h1", {}, blocked ? "Il y a quelque chose à régler" : todo.length ? "Tout marche, avec un conseil" : "Tout est en ordre"),
        el("button", { type: "button", onclick: refresh }, "Vérifier de nouveau")),
      todo.length ? el("ul", { class: "stack" }, todo.map(topicRow)) : null,
      el("section", { class: "stack" }, el("h2", {}, "En place"),
        el("dl", { class: "fine" }, fine.map((t) => el("div", {}, el("dt", {}, t.title), el("dd", { class: "note" }, t.effect))))),
      optional.length
        ? el("details", { class: "stack" }, el("summary", {}, `Facultatif (${optional.length})`), el("ul", { class: "stack" }, optional.map(topicRow)))
        : null,
      el("section", { class: "stack" }, el("h2", {}, "Toujours bloqué ?"),
        el("p", {}, "Copie ce diagnostic et colle-le dans l'app Claude : il verra ce qui ne va pas et te guidera."),
        el("div", { class: "row" }, copyButton("Copier le diagnostic", help.claude)),
        el("p", { class: "note" }, `Brick Factory ${help.version}`))),
  );
  if (help.topics.some((t) => t.running)) timer = setTimeout(refresh, 2000);
}

export default {
  id: "depannage",
  label: "Dépannage",
  mount: (element) => (root = element),
  show: refresh,
  hide: () => clearTimeout(timer),
};
