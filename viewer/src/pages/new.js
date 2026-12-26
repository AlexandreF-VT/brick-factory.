// « Nouveau projet » : un formulaire court par point de départ.
import "./new.css";
import { createJourney, searchSets } from "../api.js";
import { scene } from "../bricks.js";
import { el, plural } from "../dom.js";
import { go } from "../router.js";

const SIZES = [
  [16, "Petit", "13 cm, quelques centaines de pièces au plus"],
  [24, "Moyen", "19 cm, le bon compromis"],
  [36, "Grand", "29 cm, plus fidèle mais long à imprimer"],
];

let root;
let files = [];

export function sizeField(selected = 24) {
  return el(
    "fieldset",
    { class: "sizes" },
    el("legend", {}, "Taille du plus grand côté"),
    SIZES.map(([value, name, text]) =>
      el(
        "label",
        { class: "box" },
        el("input", { type: "radio", name: "size", value, checked: value === selected }),
        el("span", {}, el("strong", {}, name), el("span", { class: "note" }, text)),
      ),
    ),
  );
}

const field = (label, input, hint) =>
  el("label", { class: "field" }, el("span", {}, label), input, hint && el("span", { class: "note" }, hint));

const nameField = (example) =>
  field("Nom du projet", el("input", { name: "title", required: true, maxLength: 80, placeholder: example, autocomplete: "off" }));

function fileField(label, accept, multiple, hint) {
  const list = el("ul", { class: "files" });
  const input = el("input", { type: "file", class: "picker", accept, multiple, "aria-label": label });
  const refused = el("p", { class: "error", role: "alert", hidden: true });
  const known = accept.split(",").filter((type) => type.startsWith("."));
  const reads = ({ name, type }) =>
    known.some((end) => name.toLowerCase().endsWith(end)) || (accept.includes("image/*") && type.startsWith("image/"));
  const add = (given) => {
    const more = given.filter(reads);
    refused.hidden = more.length === given.length;
    refused.textContent = `Fichier non lu ici. Formats acceptés : ${multiple ? "photos" : known.join(", ")}.`;
    if (given.length && !more.length) return;
    files = multiple ? [...files, ...more].slice(0, 12) : [...more].slice(0, 1);
    input.value = "";
    list.replaceChildren(
      ...files.map((file, rank) => {
        const image = multiple && !/\.hei[cf]$/i.test(file.name);
        const picture = image && el("img", { src: URL.createObjectURL(file), alt: "" });
        if (image) picture.onload = () => URL.revokeObjectURL(picture.src);
        return el("li", {}, picture || null, el("span", {}, file.name),
          el("button", { type: "button", onclick: () => { files.splice(rank, 1); add([]); } }, "Retirer"));
      }),
    );
  };
  input.addEventListener("change", () => add([...input.files]));
  const zone = el("label", { class: "drop" }, el("strong", {}, label), el("span", { class: "note" }, hint), input,
    el("span", { class: "button" }, "Parcourir…"), el("span", { class: "note" }, "ou glisse-dépose ici"));
  zone.addEventListener("dragover", () => zone.classList.add("over"));
  zone.addEventListener("dragleave", () => zone.classList.remove("over"));
  zone.addEventListener("drop", (event) => {
    zone.classList.remove("over");
    add([...event.dataTransfer.files]);
  });
  return el("div", { class: "stack" }, zone, refused, list);
}

function setForm(submit) {
  const results = el("ul", { class: "found", "aria-live": "polite" });
  const input = el("input", { name: "query", required: true, autocomplete: "off", placeholder: "889, ou Radar Truck" });
  let timer = 0;
  let last = 0;
  const search = async () => {
    const mine = ++last;
    const query = input.value.trim();
    if (query.length < 2) return results.replaceChildren();
    let rows;
    // La première recherche ouvre le catalogue : elle peut prendre quelques secondes.
    if (!results.children.length) results.append(el("li", { class: "note" }, "Recherche…"));
    try {
      const found = await searchSets(query);
      rows = found.sets.map((set) =>
        el("li", {}, el("button", { type: "button", class: "box", onclick: () => submit({ title: set.number }) },
          el("strong", {}, set.name),
          el("span", { class: "note" }, `${set.number.replace(/-1$/, "")}, ${set.year}, ${plural(set.parts, "pièce")}`))),
      );
      if (!rows.length) rows = [el("li", { class: "note" }, "Aucun set trouvé. Les noms du catalogue sont en anglais.")];
    } catch (error) {
      rows = [el("li", { class: "error" }, error.message)];
    }
    if (mine === last) results.replaceChildren(...rows);
  };
  input.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(search, 250);
  });
  return {
    title: "Un set LEGO",
    fields: [
      field("Numéro ou nom du set", input, "Le numéro est écrit sur la boîte et sur la notice. Choisis ensuite le set dans la liste."),
      results,
      el("details", {}, el("summary", {}, "J'ai déjà un modèle 3D de ce set"),
        fileField("Choisir le fichier", ".io,.ldr,.mpd", false, "Fichier Studio (.io) ou LDraw (.ldr, .mpd). Choisis-le avant le set.")),
    ],
    button: null,
    // Entrée au clavier : un numéro suffit, sinon il faut choisir dans la liste.
    read: () => {
      if (!/^\d{3,7}(-\d+)?$/.test(input.value.trim())) throw new Error("Choisis un set dans la liste.");
      return { title: input.value.trim() };
    },
  };
}

const ideaFields = (name, example, hint) => [
  nameField(name),
  field("Décris l'objet",
    el("textarea", { name: "text", required: true, rows: 5, maxLength: 4000, placeholder: example }), hint),
];

const FORMS = {
  set: setForm,
  photo: () => ({
    title: "Un objet en photo",
    fields: [
      fileField("Choisir les photos", "image/*,.heic,.heif", true,
        "L'objet entier, net, vu de trois quarts, sur un fond simple. D'autres angles aident parfois."),
      nameField("Tasse bleue"),
      sizeField(),
      el("label", { class: "consent" }, el("input", { type: "checkbox", required: true }),
        el("span", {}, "J'accepte d'envoyer ces photos à un service gratuit en ligne (Hugging Face), sans leur lieu ni leur date. Personne n'y est reconnaissable, ou la personne est d'accord.")),
    ],
    button: "Transformer la photo",
    needsFile: "Ajoute au moins une photo.",
  }),
  idea: () => ({
    title: "Une idée",
    fields: ideaFields("Phare breton",
      "Un phare rouge et blanc de 25 cm, avec une petite maison à toit gris et des rochers.",
      "Quelques mots suffisent : Claude te pose ses questions, puis dessine la forme en 3D. Tu la regardes avant de la passer en briques."),
    button: "Préparer la demande",
  }),
  "forme-idee": () => ({
    title: "Dessiner une forme à imprimer",
    fields: ideaFields("Support de téléphone",
      "Un support de téléphone pour le bureau, incliné, avec un passage pour le câble.",
      "Quelques mots suffisent : Claude te pose ses questions, puis dessine la forme en 3D. Tu la regardes avant de préparer l'impression."),
    button: "Préparer la demande",
    sends: { source: "idea", goal: "shape" },
  }),
  "forme-fichier": () => ({
    title: "Imprimer un fichier 3D tel quel",
    fields: [
      fileField("Choisir le fichier", ".glb,.gltf,.stl,.obj,.ply,.off,.3mf", false,
        "STL, OBJ, PLY, 3MF, ou scan KIRI Engine exporté en GLB."),
      nameField("Lampe du salon"),
    ],
    button: "Voir la forme",
    needsFile: "Ajoute un fichier 3D.",
    sends: { source: "file", goal: "shape" },
  }),
  file: () => ({
    title: "Un fichier 3D",
    fields: [
      fileField("Choisir le fichier", ".glb,.gltf,.stl,.obj,.ply,.off,.3mf", false,
        "Scan KIRI Engine (exporté en GLB), ou modèle STL, OBJ, PLY, 3MF."),
      nameField("Lampe du salon"),
      sizeField(),
    ],
    button: "Transformer en briques",
    needsFile: "Ajoute un fichier 3D.",
  }),
};

function open(source) {
  files = [];
  const error = el("p", { class: "error", role: "alert", hidden: true });
  const fail = (text) => {
    error.textContent = text;
    error.hidden = !text;
  };
  const submit = async (values) => {
    fail("");
    form.classList.add("busy");
    const buttons = [...form.querySelectorAll("button")];
    for (const button of buttons) button.disabled = true;
    try {
      const journey = await createJourney({ source, ...spec.sends, ...values, files });
      go("parcours", journey.id);
    } catch (failure) {
      fail(failure.message);
    }
    for (const button of buttons) button.disabled = false;
  };
  const spec = FORMS[source](submit);
  const form = el(
    "form",
    {
      onsubmit: (event) => {
        event.preventDefault();
        if (spec.needsFile && !files.length) return fail(spec.needsFile);
        try {
          submit(spec.read ? spec.read() : Object.fromEntries(new FormData(form)));
        } catch (failure) {
          fail(failure.message);
        }
      },
    },
    ...spec.fields,
    error,
    el("div", { class: "row" },
      spec.button && el("button", { type: "submit", class: "primary" }, spec.button),
      el("a", { href: spec.sends ? "#formes" : "#accueil" }, "Annuler")),
  );
  root.replaceChildren(
    el("div", { class: "wide new" }, el("div", { class: "stack" }, el("h1", {}, spec.title), form), scene(spec.sends?.source ?? source)),
  );
  form.querySelector("input:not([type=file]), textarea")?.focus();
}

export default {
  id: "nouveau",
  label: null,
  parent: "accueil",
  mount: (element) => (root = element),
  show: (source) => open(FORMS[source] ? source : "set"),
};
