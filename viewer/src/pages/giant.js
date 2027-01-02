// Sets géants : une forme de 0,5 à 10 m, sa solidité une fois montée, ses sections à construire.
import "./new.css";
import "./maker.css";
import "./stats.css";
import "./giant.css";
import {
  createGiant, forgetGiant, giantPlan, listGiants, loadGiant, loadGiantChoices, loadGiantView, makeSection,
} from "../api.js";
import { count, el, plural, sentence } from "../dom.js";
import { GiantView, LOADS } from "../giant-view.js";
import { go, isShown } from "../router.js";

const WATCH_MS = 1500;
const decimal = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 2 });
const euros = new Intl.NumberFormat("fr-FR", { style: "currency", currency: "EUR", maximumFractionDigits: 0 });
const kilos = (value) => `${decimal.format(value >= 100 ? Math.round(value) : value)} kg`;

const PLACES = [["intérieur", "Dedans"], ["extérieur", "Dehors, au vent"]];
const STRUCTURES = [
  ["auto", "La plus simple qui tienne"],
  ["briques", "Briques emboîtées seulement"],
  ["colle", "Briques collées"],
  ["armature", "Armature en acier"],
  ["armature et colle", "Armature et colle"],
];
const WALLS = [[2, "2 tenons, le plus léger"], [3, "3 tenons"], [4, "4 tenons, deux fois plus lourd"]];

let root;
let scene; // la 3D reste la même d'un set à l'autre
let view;
let timer = 0;
let shown = null; // set géant affiché

const field = (label, input, hint) =>
  el("label", { class: "field" }, el("span", {}, label), input, hint && el("span", { class: "note" }, hint));
const select = (name, rows, chosen) =>
  el("select", { name }, rows.map(([value, text]) => el("option", { value, selected: value === chosen }, text)));
const tile = (label, value, note) =>
  el("div", {}, el("dt", {}, label), el("dd", {}, value), note && el("dd", { class: "note small" }, note));
const pressed = (label, on, onclick) => el("button", { type: "button", "aria-pressed": String(on), onclick }, label);

function spell(days) {
  if (days < 60) return plural(Math.max(1, days), "jour");
  if (days < 700) return `${Math.round(days / 30)} mois`;
  return `${decimal.format(Math.round(days / 36.5) / 10)} ans`;
}

// --- Demander --------------------------------------------------------------------------------

async function drawForm() {
  const [choices, giants] = await Promise.all([loadGiantChoices(), listGiants()]);
  const colors = choices.colors.map((name) => [name, sentence(name)]);
  const error = el("p", { class: "error", role: "alert", hidden: true });
  const tree = el("div", { class: "pair" },
    field("Tronc", select("trunk", colors, "marron")),
    field("Feuillage", select("leaves", colors, "vert")),
    field("Seconde teinte du feuillage", select("accent", [["", "Aucune"], ...colors], "vert clair")),
    field("Largeur du feuillage", select("spread", [["0.4", "Élancé"], ["0.55", "Rond"], ["0.75", "Étalé"]], "0.55")));
  const submit = el("button", { type: "submit", class: "primary" }, "Calculer la solidité");
  const form = el("form", {
    oninput: () => (tree.hidden = form.elements.source.value !== ""),
    onsubmit: async (event) => {
      event.preventDefault();
      const values = Object.fromEntries(new FormData(form));
      submit.disabled = true;
      error.hidden = true;
      try {
        const made = await createGiant({
          name: values.name.trim(),
          height_m: Number(values.height_m),
          place: values.place,
          structure: values.structure,
          wall: Number(values.wall),
          ...(values.source
            ? { project: values.source }
            : { tree: { spread: Number(values.spread), trunk: values.trunk, leaves: values.leaves, accent: values.accent || null } }),
        });
        go("geant", made.id);
      } catch (failure) {
        error.textContent = sentence(failure.message);
        error.hidden = false;
      }
      submit.disabled = false;
    },
  },
    field("Forme", select("source", [["", "Un arbre"], ...choices.sources.map((s) => [s.id, s.name])], ""),
      "Un arbre, ou une de tes formes et de tes modèles à agrandir."),
    tree,
    el("div", { class: "pair" },
      field("Nom", el("input", { name: "name", required: true, maxLength: 60, placeholder: "Grand chêne", autocomplete: "off" })),
      field("Hauteur, en mètres", el("input", { name: "height_m", type: "number", min: 0.5, max: 10, step: 0.1, value: 6, required: true })),
      field("Où sera-t-il ?", select("place", PLACES, "intérieur")),
      field("Parois", select("wall", WALLS, 2)),
      field("Montage", select("structure", STRUCTURES, "auto"), "Au-dessus de 2 m, l'app demande toujours une armature.")),
    error, el("div", { class: "row" }, submit, el("a", { href: "#accueil" }, "Annuler")));
  root.replaceChildren(el("div", { class: "wide new" },
    el("div", { class: "stack" },
      el("h1", {}, "Un set géant"),
      el("p", {}, "L'app creuse la forme, calcule si elle tient debout une fois montée, puis la coupe en sections à construire une à une."),
      form),
    el("section", { class: "stack mine" }, el("h2", {}, "Mes sets géants"),
      giants.length
        ? el("ul", { class: "giants" }, giants.map((one) => el("li", {},
            el("a", { class: "box", href: `#geant/${one.id}` }, el("strong", {}, one.name),
              el("span", { class: "note" }, [`${decimal.format(one.height_m)} m`, one.kg && kilos(one.kg),
                one.holds === undefined ? "à finir" : one.holds ? "tient debout" : "ne tient pas"].filter(Boolean).join(", "))))))
        : el("p", { class: "note" }, "Rien encore."))));
}

// --- Résultat --------------------------------------------------------------------------------

function verdict(found) {
  const { solidity: solid } = found;
  const how = sentence(found.about);
  if (!solid.holds) {
    return el("div", { class: "box verdict bad", role: "status" }, el("strong", {}, "Ne tient pas"),
      el("p", {}, `${how} : ${solid.problems.join(" ; ")}.`),
      el("p", {}, "Essaie moins haut, une autre forme, un autre montage ou des parois plus épaisses."));
  }
  return el("div", { class: "box verdict", role: "status" }, el("strong", {}, "Tient debout, d'après le calcul"),
    el("p", {}, `${how}.`));
}

function shopping({ solidity: solid }) {
  const { frame } = solid;
  const rows = [];
  if (frame) {
    rows.push(["Mât, acier", frame.mast, `${decimal.format(frame.mast_m)} m`]);
    for (const bars of frame.arms) rows.push([plural(bars.count, "bras", "bras"), bars.tube, `${decimal.format(bars.metres)} m`]);
    if (frame.rods) rows.push([plural(frame.rods, "tige filetée", "tiges filetées"), "M8", `${decimal.format(frame.rods_m)} m`]);
  }
  if (solid.base_m) rows.push(["Socle carré", "fixé au pied", `${decimal.format(solid.base_m)} m de côté`]);
  if (solid.ballast_kg) rows.push(["Lest sur le socle", "béton ou sable", kilos(solid.ballast_kg)]);
  if (!rows.length) return null;
  return el("section", { class: "stack" }, el("h2", {}, frame ? "Armature et socle" : "Socle"),
    el("table", { class: "steel" }, el("tbody", {}, rows.map((row) => el("tr", {}, row.map((text) => el("td", {}, text)))))),
    frame && el("p", { class: "note" }, `L'acier pèse ${kilos(frame.weight_kg)}. Chaque bras finit par une platine prise entre deux rangs de briques.`));
}

function sections(found, storey) {
  const mine = found.sections.filter((one) => one.storey === storey);
  const error = el("p", { class: "error", role: "alert", hidden: true });
  const where = ([x, y]) => {
    const parts = [Math.abs(x) > 5 && `${Math.abs(x)} cm à ${x > 0 ? "droite" : "gauche"}`, Math.abs(y) > 5 && `${Math.abs(y)} cm vers ${y > 0 ? "le fond" : "l'avant"}`];
    return parts.filter(Boolean).join(", ") || "au centre";
  };
  return el("section", { class: "stack" },
    el("h2", {}, `Étage ${storey} : ${plural(mine.length, "section")}`),
    el("p", { class: "note" }, "Seule, une section peut se déboîter ou basculer : le contrôle de la page Modèle le signale. Cale-la par-dessous jusqu'à ce que ses voisines ou un bras la tiennent."),
    error,
    el("ul", { class: "sections" }, mine.map((one) => {
      const made = found.made[one.number];
      const button = made
        ? el("a", { class: "button", href: `#modele/${made.project}/${made.version}` }, "Ouvrir")
        : el("button", {
            type: "button",
            onclick: async () => {
              button.disabled = true;
              button.textContent = "En cours…";
              try {
                const fresh = await makeSection(found.id, one.number);
                go("modele", `${fresh.project}/${fresh.version}`);
              } catch (failure) {
                error.textContent = sentence(failure.message);
                error.hidden = false;
              }
              button.disabled = false;
              button.textContent = "Mettre en briques";
            },
          }, "Mettre en briques");
      return el("li", {}, el("strong", {}, `Section ${one.number}`),
        el("span", { class: "note" }, `${where(one.at_cm)}, ${kilos(one.kg)}, environ ${plural(one.pieces, "pièce")}`), button);
    })));
}

async function drawResult(found) {
  const { solidity: solid } = found;
  const [wide, deep, high] = found.size_m.map((m) => decimal.format(m));
  const list = el("div", {}, sections(found, 1));
  const legend = el("ul", { class: "tones-list legend" });
  const buttons = el("div", { class: "row filters", role: "group", "aria-label": "Colorer selon" });
  const show = (kind) => {
    view.paint(kind);
    const rows = kind === "loads" ? LOADS.map(([, value, text]) => [value, text]) : found.colors.map((c) => [c.value, `${c.name}, ${kilos(c.kg)}`]);
    legend.replaceChildren(...rows.map(([value, text]) => {
      const swatch = el("span", { class: "swatch" });
      swatch.style.backgroundColor = value;
      return el("li", {}, swatch, text);
    }));
    buttons.replaceChildren(pressed("Couleurs", kind === "colors", () => show("colors")), pressed("Effort des tenons", kind === "loads", () => show("loads")));
  };
  const output = el("output", {}, `${found.storeys} sur ${found.storeys}`);
  const slider = el("input", {
    type: "range", min: 1, max: found.storeys, step: 1, value: found.storeys, "aria-label": "Monté jusqu'à l'étage",
    oninput: () => {
      const storey = Number(slider.value);
      output.textContent = `${storey} sur ${found.storeys}`;
      view.upTo(storey === found.storeys ? Infinity : storey);
      list.replaceChildren(sections(found, storey));
    },
  });
  const remove = el("button", {
    type: "button",
    onclick: async () => {
      if (remove.dataset.sure) {
        await forgetGiant(found.id);
        return go("geant");
      }
      remove.dataset.sure = "oui";
      remove.textContent = "Oui, effacer ce calcul";
    },
  }, "Effacer ce calcul");
  root.replaceChildren(el("div", { class: "wide giant" },
    el("div", { class: "stack" },
      el("a", { class: "back", href: "#geant" }, "Sets géants"), el("h1", {}, found.name),
      verdict(found),
      el("dl", { class: "tiles" },
        tile("Taille", `${high} m`, `${wide} × ${deep} m au sol`),
        tile("Briques", kilos(found.kg), `environ ${plural(found.pieces, "pièce")}`),
        tile("Filament", euros.format(found.cost.filament), `et ${euros.format(found.cost.electricity)} d'électricité`),
        tile("Impression sans arrêt", spell(found.print_days), "ordre de grandeur, une imprimante")),
      solid.warnings.length || found.warnings.length
        ? el("ul", { class: "cautions" }, [...solid.warnings, ...found.warnings].map((text) => el("li", {}, text))) : null),
    el("div", { class: "stack" },
      scene,
      el("div", { class: "row" }, buttons,
        el("label", { class: "row" }, el("input", { type: "checkbox", onchange: (event) => view.open(event.target.checked) }), "Ouvrir en deux")),
      el("label", { class: "row climb" }, "Monté jusqu'à l'étage", slider, output),
      legend),
    el("div", { class: "stack" }, shopping(found),
      el("section", { class: "stack" }, el("h2", {}, "Ce que le calcul vérifie"),
        el("ul", { class: "checks" },
          el("li", {}, solid.load === null ? "Tenons : calcul non abouti." : `Tenon le plus chargé : ${Math.round(solid.load * 100)} % au plus de ce qu'il retient (limite 50 %).`),
          el("li", {}, `Renversement : ce qui le retient vaut ${decimal.format(solid.tipping)} fois la poussée (limite 1,5), avec ${kilos(solid.push_kg)} poussés de côté.`),
          el("li", {}, `Écrasement des briques du bas : ${decimal.format(solid.crush * 100)} % de leur résistance.`),
          solid.frame && el("li", {}, `Mât : ${Math.round(solid.frame.stress * 100)} % de la limite de l'acier, le sommet bouge de ${decimal.format(solid.frame.sway_mm / 10)} cm.`))),
      el("div", { class: "row" }, el("a", { class: "button", href: giantPlan(found.id), download: "" }, "Plan de montage (tableur)"), remove)),
    list));
  const data = await loadGiantView(found.id);
  if (shown !== found.id) return;
  view ??= new GiantView(scene);
  view.resize();
  view.show(data);
  show("colors");
}

async function follow(id) {
  clearTimeout(timer);
  try {
    const found = await loadGiant(id);
    if (shown !== id || !isShown("geant")) return;
    if (found.status === "done") return await drawResult(found);
    const failed = found.status === "failed";
    root.replaceChildren(el("div", { class: "wide" }, el("a", { class: "back", href: "#geant" }, "Sets géants"), el("h1", {}, found.name),
      failed
        ? el("p", { class: "error", role: "alert" }, sentence(found.error))
        : el("div", { class: "stack", role: "status" }, el("progress", {}), el("p", {}, `${found.progress || "Démarrage"}…`),
            el("p", { class: "note" }, "Une à cinq minutes. Tu peux quitter cette page, le calcul continue."))));
    if (!failed) timer = setTimeout(() => follow(id), WATCH_MS);
  } catch (error) {
    root.replaceChildren(el("div", { class: "wide" }, el("a", { class: "back", href: "#geant" }, "Sets géants"), el("p", { class: "error" }, sentence(error.message))));
  }
}

export default {
  id: "geant",
  label: null,
  parent: "accueil",
  mount(element) {
    root = element;
    scene = el("div", { class: "giant-scene", role: "img", "aria-label": "Set géant en 3D, à côté d'une personne de 1,75 m" });
  },
  async show(id) {
    shown = id || null;
    clearTimeout(timer);
    if (shown) return follow(shown);
    try {
      await drawForm();
    } catch (error) {
      root.replaceChildren(el("div", { class: "wide" }, el("p", { class: "error" }, sentence(error.message))));
    }
  },
  hide() {
    shown = null;
    clearTimeout(timer);
  },
};
