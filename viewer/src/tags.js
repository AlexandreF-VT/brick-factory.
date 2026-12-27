// Étiquettes d'un projet : les montrer, les choisir, les écrire.
import "./tags.css";
import { saveTags } from "./api.js";
import { el } from "./dom.js";

// Sans accents ni majuscules : « Eté » trouve « été ».
export const plain = (text) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

const same = (a, b) => a.localeCompare(b, "fr", { sensitivity: "accent" }) === 0;
const sorted = (tags) => [...tags].sort((a, b) => a.localeCompare(b, "fr"));

export const tagsOf = (projects) => sorted(new Set(projects.flatMap((p) => p.tags)));

// `extra` : un bouton, à la suite des étiquettes.
export const tagList = (tags, extra) =>
  tags.length || extra
    ? el("ul", { class: "tags" }, tags.map((tag) => el("li", { class: "word" }, tag)), extra ? el("li", {}, extra) : null)
    : null;

// Fenêtre de choix. Celles des autres projets sont proposées ; `done` reçoit la nouvelle liste.
export function editTags(project, known, done) {
  const chosen = new Set(project.tags);
  const options = new Set([...known, ...project.tags]);
  const choices = el("div", { class: "row choices-of-tags", role: "group", "aria-label": "Étiquettes" });
  const field = el("input", { id: "new-tag", maxLength: 34, autocomplete: "off" });
  const problem = el("p", { class: "error", role: "alert", hidden: true });

  const draw = () =>
    choices.replaceChildren(
      ...sorted(options).map((tag) =>
        el("button", {
          type: "button", class: "tag", "aria-pressed": String(chosen.has(tag)),
          onclick: () => { if (!chosen.delete(tag)) chosen.add(tag); draw(); },
        }, tag)),
    );
  const add = () => {
    const text = field.value.trim().replace(/^#+/, "").replace(/\s+/g, " ").trim();
    if (text) {
      const tag = [...options].find((known) => same(known, text)) ?? text;
      options.add(tag);
      chosen.add(tag);
    }
    field.value = "";
    draw();
  };
  field.onkeydown = (event) => {
    if (event.key !== "Enter" || !field.value.trim()) return;
    event.preventDefault(); // Entrée ajoute le mot ; un champ vide enregistre
    add();
  };

  const save = async (event) => {
    event.preventDefault();
    add();
    try {
      const { tags } = await saveTags(project.id, [...chosen]);
      box.close();
      done(tags);
    } catch (error) {
      problem.textContent = error.message;
      problem.hidden = false;
    }
  };
  const box = el("dialog", { class: "sure", onclose: () => box.remove() },
    el("form", { onsubmit: save },
      el("h2", {}, `Étiquettes de « ${project.name} »`),
      choices,
      el("label", { for: "new-tag" }, "Nouvelle étiquette"),
      el("div", { class: "row new-tag" }, field, el("button", { type: "button", onclick: () => { add(); field.focus(); } }, "Ajouter")),
      problem,
      el("div", { class: "row" },
        el("button", { type: "button", onclick: () => box.close() }, "Annuler"),
        el("button", { type: "submit", class: "primary" }, "Enregistrer"))));
  draw();
  document.body.append(box);
  box.showModal();
  field.focus();
}
