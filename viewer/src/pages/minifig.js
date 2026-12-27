// Minifig : chaque choix se voit aussitôt en 3D.
import "./new.css";
import "./maker.css";
import { createMinifig, loadMinifigChoices, previewMinifig } from "../api.js";
import { el, sentence } from "../dom.js";
import { go } from "../router.js";
import { Stage } from "../stage.js";

const WAIT_MS = 150;

let form;
let view;
let error;
let stage = null;
let timer = 0;
let last = 0;
let ready = false;

const field = (label, input, hint) =>
  el("label", { class: "field" }, el("span", {}, label), input, hint && el("span", { class: "note" }, hint));

function fail(text) {
  error.textContent = text ? sentence(text) : "";
  error.hidden = !text;
}

function read() {
  const { title: _, ...wanted } = Object.fromEntries(new FormData(form));
  for (const name of ["arms_color", "hips_color"]) wanted[name] ||= null;
  return wanted;
}

function refresh() {
  clearTimeout(timer);
  timer = setTimeout(async () => {
    const mine = ++last;
    try {
      const model = await previewMinifig(read());
      const scene = await stage?.load(model.ldraw, model.bricks);
      if (mine !== last || !stage) return;
      const seen = stage.pieces.length > 0;
      const [from, to] = [stage.camera.position.clone(), stage.controls.target.clone()];
      stage.show(scene);
      if (seen) stage.lookFrom(from, to); // garder l'angle choisi
      else stage.face();
      fail("");
    } catch (failure) {
      if (mine === last) fail(failure.message);
    }
  }, WAIT_MS);
}

async function submit(event) {
  event.preventDefault();
  const button = form.querySelector("[type=submit]");
  button.disabled = true;
  try {
    const made = await createMinifig(form.elements.title.value.trim(), read());
    go("modele", `${made.project}/${made.version}`);
  } catch (failure) {
    fail(failure.message);
  }
  button.disabled = false;
}

function draw({ colors, defaults, ...lists }) {
  const list = (name) => el("select", { name }, lists[name].map((value) => el("option", { value, selected: value === defaults[name] }, sentence(value))));
  const color = (name, like) => {
    const swatch = el("span", { class: "swatch" });
    const select = el("select", { name }, like && el("option", { value: "" }, like),
      colors.map((c) => el("option", { value: c.name, selected: c.name === defaults[name] }, sentence(c.name))));
    const paint = () => (swatch.style.backgroundColor = colors.find((c) => c.name === select.value)?.value ?? "transparent");
    select.addEventListener("input", paint);
    paint();
    return el("span", { class: "tinted" }, swatch, select);
  };
  const group = (title, ...fields) => el("fieldset", { class: "group" }, el("legend", {}, title), el("div", { class: "pair" }, fields));
  form.replaceChildren(
    field("Nom du projet", el("input", { name: "title", required: true, maxLength: 80, placeholder: "Mini Alex", autocomplete: "off" })),
    group("Tête",
      field("Coiffure", list("hair")), field("Couleur", color("hair_color")),
      field("Visage", list("face")), field("Détail", list("extra")), field("Peau", color("skin"))),
    group("Corps",
      field("Torse", color("torso_color")), field("Bras", color("arms_color", "Comme le torse")),
      field("Motif", list("motif")),
      field("Texte sur le torse", el("input", { name: "text", maxLength: 3, value: defaults.text, autocomplete: "off" }), "3 lettres ou chiffres, à la place du motif.")),
    group("Jambes et accessoire",
      field("Jambes", color("legs_color")), field("Bassin", color("hips_color", "Comme les jambes")),
      field("Dans la main", list("tool")), field("Couleur de l'accessoire", color("tool_color"))),
    el("p", { class: "note" }, "Le visage et le motif sortent en relief de 0,4 mm, dans la couleur de la pièce : un feutre fin les fait ressortir. À imprimer avec la buse de 0,2 mm."),
    error,
    el("div", { class: "row" },
      el("button", { type: "submit", class: "primary" }, "Créer la minifig"), el("a", { href: "#accueil" }, "Annuler")),
  );
  ready = true;
}

export default {
  id: "minifig",
  label: null,
  parent: "accueil",
  mount(root) {
    error = el("p", { class: "error", role: "alert", hidden: true });
    form = el("form", { onsubmit: submit, oninput: ({ target }) => target.name !== "title" && refresh() }, error);
    view = el("div", { class: "result figure" });
    root.append(el("div", { class: "wide new maker" }, el("div", { class: "stack" }, el("h1", {}, "Une minifig"), form), view));
  },
  async show() {
    if (ready) return;
    try {
      stage ??= new Stage(view, () => {});
    } catch {
      view.append(el("p", {}, "La 3D n'est pas disponible dans ce navigateur."));
    }
    try {
      draw(await loadMinifigChoices());
      refresh();
    } catch (failure) {
      fail(failure.message);
    }
  },
};
