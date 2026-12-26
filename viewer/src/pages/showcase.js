// Vitrine : une création en grand, son résumé, et de quoi la donner à d'autres outils.
import "./showcase.css";
import { loadExports, loadLibrary, loadShowcase, saveStory } from "../api.js";
import { count, el, plural, sentence } from "../dom.js";
import { editTags, tagList, tagsOf } from "../tags.js";

const TOOLS = {
  studio: ["BrickLink Studio", "Le modèle complet. Dans Studio : File, puis Import.", "Modèle .ldr"],
  rebrickable: ["Rebrickable", "La liste de pièces. Sur une de tes listes : Import/Delete Parts.", "Liste .csv"],
  bricklink: ["BrickLink", "Pour voir le prix des vraies pièces : Wanted List, Upload, BrickLink XML.", "Liste .xml"],
};

const day = new Intl.DateTimeFormat("fr-FR", { dateStyle: "long" });
const date = (iso) => day.format(new Date(iso));

let root;
let wanted = "";

function colors(card) {
  if (!card.colors.length) return null;
  return el("section", { class: "stack" }, el("h2", {}, plural(card.colors.length, "couleur")),
    el("ul", { class: "shades" }, card.colors.map((color) => {
      const dot = el("span", { class: "shade" });
      dot.style.background = color.value;
      return el("li", {}, dot, el("span", {}, sentence(color.name)), el("span", { class: "note" }, count(color.count)));
    })));
}

function story(card) {
  const box = el("div", { class: "stack" });
  const read = () => box.replaceChildren(
    card.story ? el("p", { class: "story" }, card.story) : "",
    el("button", { type: "button", onclick: write }, card.story ? "Modifier le résumé" : "Écrire un résumé"));
  const write = () => {
    const field = el("textarea", { rows: 5, maxLength: 610, value: card.story, "aria-label": "Résumé" });
    const problem = el("p", { class: "error", role: "alert", hidden: true });
    box.replaceChildren(el("form", {
      class: "stack",
      onsubmit: async (event) => {
        event.preventDefault();
        try {
          card.story = (await saveStory(card.id, field.value)).story;
          read();
        } catch (error) {
          problem.textContent = error.message;
          problem.hidden = false;
        }
      },
    }, field, problem, el("div", { class: "row" },
      el("button", { type: "submit", class: "primary" }, "Enregistrer"),
      el("button", { type: "button", onclick: read }, "Annuler"))));
    field.focus();
  };
  read();
  return box;
}

function tags(card) {
  const box = el("div", { class: "row" });
  const draw = () => box.replaceChildren(
    tagList(card.tags) ?? "",
    el("button", { type: "button", onclick: async () => {
      const known = await loadLibrary().then(tagsOf, () => []);
      editTags(card, known, (now) => { card.tags = now; draw(); });
    } }, card.tags.length ? "Changer les étiquettes" : "Ajouter des étiquettes"));
  draw();
  return box;
}

async function exportsOf(card, list) {
  try {
    const files = await loadExports(card.id, card.version);
    list.replaceChildren(...files.map((file) => {
      const [title, how, label] = TOOLS[file.format];
      return el("li", {},
        el("div", {}, el("h3", {}, title), el("p", { class: "note" }, how),
          file.notes.map((text) => el("p", { class: "caution" }, `${sentence(text)}.`))),
        // L'app ouvre un nouvel onglet dans le navigateur, qui range le fichier.
        el("a", { class: "button", href: file.url, target: "_blank", rel: "noopener" }, label));
    }));
  } catch (error) {
    list.replaceChildren(el("li", { class: "error" }, sentence(error.message)));
  }
}

function draw(card) {
  const list = el("ul", { class: "box exports" }, el("li", { class: "note" }, "Préparation des fichiers…"));
  const image = el("img", { src: card.picture, alt: `Le modèle ${card.name}, monté`, onerror: () => {
    image.replaceWith(el("p", { class: "note" }, "Image indisponible : la bibliothèque de pièces manque. ", el("a", { href: "#depannage" }, "Voir comment faire")));
  } });
  const made = card.built_at ? `Monté le ${date(card.built_at)}` : `Commencé le ${date(card.created_at)}`;
  root.replaceChildren(el("div", { class: "wide" },
    el("a", { class: "back", href: card.shape ? "#formes" : "#projets" }, card.shape ? "Formes 3D" : "Mes projets"),
    el("div", { class: "showcase" },
      el("div", { class: "box portrait" }, image),
      el("div", { class: "words" },
        el("div", { class: "stack" }, el("h1", {}, card.name), el("p", { class: "note" }, made)),
        story(card),
        tags(card),
        el("dl", { class: "figures" }, card.facts.map(({ label, value }) => el("div", {}, el("dt", {}, label), el("dd", {}, value)))),
        el("div", { class: "row" },
          el("a", { class: "button primary", href: card.poster, target: "_blank", rel: "noopener" }, "Enregistrer l'image"),
          el("a", { class: "button", href: `#modele/${encodeURIComponent(`${card.id}/${card.version}/model`)}` }, "Voir en 3D"),
          card.notice ? el("a", { href: card.notice, target: "_blank", rel: "noopener" }, "Notice") : null))),
    colors(card) ?? "",
    card.shape ? "" : el("section", { class: "stack" }, el("h2", {}, "Comparer avec de vraies pièces"), list)));
  if (!card.shape) exportsOf(card, list);
}

export default {
  id: "vitrine",
  label: null,
  parent: "projets",
  mount(element) {
    root = element;
  },
  async show(project) {
    wanted = project;
    root.replaceChildren(el("div", { class: "wide" }, el("p", { class: "note" }, "Ouverture de la fiche…")));
    try {
      const card = await loadShowcase(project);
      if (project === wanted) draw(card);
    } catch (error) {
      if (project !== wanted) return;
      root.replaceChildren(el("div", { class: "wide" }, el("p", { class: "error" }, sentence(error.message)), el("a", { href: "#projets" }, "Mes projets")));
    }
  },
};
