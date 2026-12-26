// Supprimer un projet : il part à la corbeille tout de suite, et « Annuler » le ramène.
// Pas de question avant : rien n'est perdu. Seul « Effacer » en pose une.
import "./trash.css";
import { discardProject, restoreProject } from "./api.js";
import { el } from "./dom.js";

//: Émis après une suppression ; `detail` est l'identifiant du projet.
export const GONE = "project-gone";
const LASTS_MS = 13_000;

let toast = null;
let timer = 0;

// Message en bas de la fenêtre, avec un bouton facultatif.
export function tell(text, label, action) {
  toast ??= document.body.appendChild(el("div", { class: "toast", role: "status" }));
  const close = () => (toast.hidden = true);
  const wait = () => {
    clearTimeout(timer);
    timer = setTimeout(close, LASTS_MS);
  };
  // Tant que la souris est dessus, le bouton ne s'échappe pas.
  toast.onmouseenter = () => clearTimeout(timer);
  toast.onmouseleave = wait;
  toast.hidden = false;
  toast.replaceChildren(
    el("span", {}, text),
    label ? el("button", { type: "button", onclick: () => { close(); action(); } }, label) : "",
    el("button", { type: "button", class: "close", "aria-label": "Fermer ce message", onclick: close }, "×"),
  );
  wait();
}

export function trashIcon() {
  const icon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  icon.setAttribute("viewBox", "0 0 21 21");
  icon.setAttribute("aria-hidden", "true");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", "M3 5.5h15M8 5.5V3h5v2.5M5 5.5l1 13h9l1-13M8.7 9v6M12.3 9v6");
  icon.append(path);
  return icon;
}

// `done` redessine la page, après la suppression comme après « Annuler ».
export function trashButton(project, done) {
  return el("button", {
    type: "button", class: "bin", title: "Supprimer", "aria-label": `Supprimer ${project.name}`,
    onclick: async ({ currentTarget: button }) => {
      button.disabled = true;
      try {
        await discardProject(project.id);
      } catch (error) {
        button.disabled = false;
        return tell(`« ${project.name} » n'est pas supprimé : ${error.message}.`);
      }
      window.dispatchEvent(new CustomEvent(GONE, { detail: project.id }));
      done();
      tell(`« ${project.name} » est dans la corbeille.`, "Annuler", () => bringBack(project, done));
    },
  }, trashIcon());
}

export async function bringBack(project, done) {
  if (toast) toast.hidden = true; // son « Annuler » ne servirait plus à rien
  try {
    await restoreProject(project.id);
    done();
  } catch (error) {
    tell(`« ${project.name} » n'est pas rétabli : ${error.message}.`);
  }
}

// Question avant un geste définitif. Rend vrai si la réponse est oui.
export function sure(title, text, label) {
  return new Promise((resolve) => {
    const box = el("dialog", { class: "sure", onclose: () => { box.remove(); resolve(box.returnValue === "yes"); } },
      el("form", { method: "dialog" },
        el("h2", {}, title), el("p", {}, text),
        el("div", { class: "row" },
          el("button", { value: "no", autofocus: true }, "Garder"),
          el("button", { value: "yes", class: "danger" }, label))));
    document.body.append(box);
    box.showModal();
  });
}
