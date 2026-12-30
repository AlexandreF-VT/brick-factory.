// Tous les sets LEGO : la vraie photo de chacun, agrandie d'un clic, et sa notice.
import "./catalog.css";
import {
  browseSets, createJourney, downloadNotice, loadCatalog, loadSet, pauseSearch, searchNotice,
  setPicture, startRepair,
} from "../api.js";
import { copy, count, el, plural } from "../dom.js";
import { go } from "../router.js";

const PAGE = 60;
const POLL_MS = 2000;
const STATES = [
  ["", "Toutes"],
  ["found", "Avec notice"],
  ["pending", "À chercher"],
  ["waiting", "En attente"],
  ["claude", "À confier à Claude"],
];
const SORTS = { recent: "Plus récents", old: "Plus anciens", parts: "Plus de pièces", name: "Nom" };
const day = new Intl.DateTimeFormat("fr-FR", { day: "numeric", month: "long" });

const filters = { q: "", theme: "", decade: "", sort: "recent", notice: "", everything: false };
let root;
let shelf;
let viewer;
let shown = [];
let total = 0;
let request = 0;
let timer = 0;

const label = (set) => set.number.replace(/-1$/, "");

function status({ notice }) {
  switch (notice.state) {
    case "found":
      if (notice.files.length) return "Notice sur ce Mac";
      if (notice.doubt) return `Notice à vérifier : ${notice.source}`;
      return notice.model ? "Notice à créer depuis un modèle 3D" : `Notice : ${notice.source}`;
    case "waiting":
      return `Rien trouvé. Recherche approfondie à partir du ${day.format(new Date(notice.next_at))}`;
    case "claude":
      return "Introuvable automatiquement";
    case "none":
      return "Livre ou objet dérivé, sans notice";
    default:
      return "Notice pas encore cherchée";
  }
}

const link = (href, text) =>
  el("a", { class: "button", href, target: "_blank", rel: "noopener" }, text);

// Un bouton qui attend la réponse du moteur, puis redessine la fiche ou dit ce qui a raté.
function action(text, busy, work) {
  return el("button", {
    type: "button",
    onclick: async ({ currentTarget: button }) => {
      button.disabled = true;
      button.textContent = busy;
      button.parentElement.querySelector(".error")?.remove();
      try {
        await work();
      } catch (error) {
        button.disabled = false;
        button.textContent = text;
        button.parentElement.append(el("p", { class: "error", role: "alert" }, error.message));
      }
    },
  }, text);
}

async function download(set, update) {
  let now = await downloadNotice(set.number);
  while (now.notice.downloading) {
    await new Promise((resolve) => setTimeout(resolve, POLL_MS));
    now = await loadSet(set.number);
  }
  if (!now.notice.files.length) {
    throw new Error("Téléchargement impossible. Le lien vers la page reste utilisable.");
  }
  update(now);
}

const createProject = (set) => async () => {
  const journey = await createJourney({ source: "set", title: set.number });
  viewer.close();
  go("parcours", journey.id);
};

function actions(set, update, detailed) {
  const { notice } = set;
  const rows = [];
  // Le but de l'app d'abord : construire ce set. La notice, si elle vient d'un modèle 3D, en fait partie.
  if (notice.state !== "none") {
    const build = action("Construire", "Préparation…", createProject(set));
    build.title = "En faire un projet : modèle 3D, notice et plateaux";
    if (detailed) build.className = "primary";
    rows.push(build);
  }
  if (notice.files.length) {
    const many = notice.files.length > 1;
    const files = detailed ? notice.files : notice.files.slice(0, 1);
    rows.push(...files.map((url, n) => link(url, many && detailed ? `Livret ${n + 1}` : detailed ? "Ouvrir la notice" : "Notice")));
  } else if (notice.model) {
    // « Construire » écrit cette notice.
  } else if (notice.page) {
    rows.push(link(notice.page, detailed ? "Voir la notice" : "Notice"));
    if (detailed && /LEGO|Internet Archive/.test(notice.source)) {
      rows.push(action("Télécharger sur ce Mac", "Téléchargement…", () => download(set, update)));
    }
  } else if (notice.state === "claude") {
    rows.push(askClaude(`Avec Brick Factory, cherche partout la notice ${named(set)}. Les recherches automatiques n'ont rien donné.`));
  } else {
    const search = action(detailed ? "Chercher la notice" : "Chercher", "Recherche…", async () => update(await searchNotice(set.number)));
    search.title = "Chercher la notice";
    rows.push(search);
  }
  return el("div", { class: "row actions" }, rows);
}

const facts = (set) =>
  [label(set), set.year, set.parts ? plural(set.parts, "pièce") : null].filter(Boolean).join(", ");

const askClaude = (text) =>
  action("Demander à Claude", "Copié, colle-le dans Claude", async () => {
    if (!(await copy(text))) throw new Error("Copie impossible.");
  });

const named = (set) => `du set LEGO ${set.number} (${set.name}, ${set.year})`;

function photo(set, size) {
  const small = size === "small";
  const missing = () =>
    el("div", { class: "missing" }, el("p", {}, "Pas de photo disponible"),
      small ? null : askClaude(`Avec Brick Factory, cherche sur le web une photo fidèle ${named(set)} et ajoute-la avec set_library.`));
  return el("img", {
    loading: small ? "lazy" : "eager",
    alt: small ? "" : `Photo du set ${set.name}`,
    src: setPicture(set.number, size),
    onerror: ({ target }) => target.replaceWith(missing()),
  });
}

function card(set) {
  const node = el(
    "li",
    { class: "box set", "data-notice": set.notice.state },
    el("button", { type: "button", class: "photo", "aria-label": `Agrandir la photo de ${set.name}`, onclick: () => enlarge(set.number) },
      photo(set, "small")),
    el("strong", {}, set.name),
    el("p", { class: "note" }, facts(set)),
    set.gift ? el("p", { class: "note" }, `Cadeau aux employés LEGO, Noël ${set.year}`) : null,
    el("p", { class: "found-state" }, status(set)),
    actions(set, (now) => replace(now), false),
  );
  node.dataset.number = set.number;
  return node;
}

function replace(set) {
  shown = shown.map((one) => (one.number === set.number ? set : one));
  for (const node of shelf.children) {
    if (node.dataset.number === set.number) node.replaceWith(card(set));
  }
}

// --- Photo en grand ---------------------------------------------------------------------------

function enlarge(number) {
  const rank = shown.findIndex((set) => set.number === number);
  const set = shown[rank];
  if (!set) return;
  const update = (now) => {
    replace(now);
    if (viewer.open && viewer.dataset.number === now.number) enlarge(now.number);
  };
  const move = (step, text) => {
    const next = shown[rank + step];
    return el("button", { type: "button", disabled: !next, onclick: () => enlarge(next.number) }, text);
  };
  viewer.dataset.number = number;
  viewer.replaceChildren(
    el("div", { class: "large" }, photo(set, "large")),
    el("div", { class: "facts" },
      el("h2", {}, set.name),
      el("p", {}, facts(set)),
      el("p", { class: "note" }, set.theme),
      set.gift ? el("p", { class: "note" }, `Offert aux employés de LEGO à Noël ${set.year}, jamais vendu en magasin.`) : null,
      el("p", { class: "found-state", "data-notice": set.notice.state }, status(set)),
      set.notice.doubt
        ? el("p", { class: "note" }, "Ce numéro a servi à plusieurs sets : vérifie que la notice est la bonne.")
        : null,
      actions(set, update, true),
      el("div", { class: "row" },
        el("a", { href: set.url, target: "_blank", rel: "noopener" }, "Fiche Rebrickable")),
      el("div", { class: "row moves" }, move(-1, "Précédent"), move(1, "Suivant"),
        el("button", { type: "button", onclick: () => viewer.close() }, "Fermer"))),
  );
  if (!viewer.open) viewer.showModal();
}

function onKey(event) {
  const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
  if (!step) return;
  const next = shown[shown.findIndex((set) => set.number === viewer.dataset.number) + step];
  if (next) enlarge(next.number);
}

// --- Liste --------------------------------------------------------------------------------------

async function load(more = false) {
  const mine = ++request;
  const query = Object.fromEntries(Object.entries(filters).filter(([, value]) => value));
  try {
    const found = await browseSets({ ...query, offset: more ? shown.length : 0, limit: PAGE });
    if (mine !== request) return;
    total = found.total;
    shown = more ? [...shown, ...found.sets] : found.sets;
    if (more) shelf.append(...found.sets.map(card));
    else shelf.replaceChildren(...found.sets.map(card));
    drawStates(found.counts);
    root.querySelector(".count").textContent = total ? plural(total, "set") : "Aucun set ne correspond. Les noms sont en anglais.";
    root.querySelector(".more").hidden = shown.length >= total;
  } catch (error) {
    if (mine === request) root.querySelector(".count").textContent = error.message;
  }
}

function drawStates(counts) {
  const all = Object.values(counts).reduce((sum, value) => sum + value, 0);
  root.querySelector(".filters").replaceChildren(
    ...STATES.filter(([key]) => !key || counts[key] || key === filters.notice).map(([key, text]) =>
      el("button", { type: "button", "aria-pressed": String(key === filters.notice), onclick: () => { filters.notice = key; load(); } },
        `${text} (${count(key ? (counts[key] ?? 0) : all)})`)),
  );
}

function drawSearch({ running, paused }) {
  const text = paused
    ? "La recherche automatique des notices est en pause."
    : running
      ? "Recherche automatique des notices en cours, un set toutes les quelques secondes. Tu peux fermer l'app."
      : "La recherche des notices reprend toute seule quand un set est à revoir.";
  root.querySelector(".search-state").replaceChildren(
    el("span", {}, text),
    el("button", { type: "button", onclick: async () => drawSearch(await pauseSearch(!paused)) }, paused ? "Reprendre" : "Mettre en pause"),
  );
}

const choice = (name, text, options) =>
  el("label", {}, `${text} `,
    el("select", { onchange: ({ target }) => { filters[name] = target.value; load(); } },
      options.map(([value, title]) => el("option", { value, selected: value === filters[name] }, title))));

function build(overview) {
  shelf = el("ul", { class: "shelf" });
  root.replaceChildren(
    el("div", { class: "wide" },
      el("div", { class: "row title" }, el("h1", {}, "Tous les sets LEGO"),
        el("input", {
          type: "search", "aria-label": "Chercher un set", placeholder: "Numéro ou nom anglais",
          value: filters.q,
          oninput: ({ target }) => {
            filters.q = target.value.trim();
            clearTimeout(timer);
            timer = setTimeout(load, 200);
          },
        })),
      el("div", { class: "row choices-row" },
        choice("theme", "Thème", [["", "Tous"], ...[...overview.collections, ...overview.themes].map((name) => [name, name])]),
        choice("decade", "Années", [["", "Toutes"], ...overview.decades.map((year) => [String(year), `${year} à ${year + 9}`])]),
        choice("sort", "Trier par", Object.entries(SORTS)),
        el("label", {}, el("input", { type: "checkbox", checked: filters.everything, onchange: ({ target }) => { filters.everything = target.checked; load(); } }),
          " Livres et objets dérivés aussi")),
      el("div", { class: "row title" },
        el("div", { class: "row filters", role: "group", "aria-label": "Notice" }),
        el("p", { class: "count note", role: "status" }, "Ouverture du catalogue…")),
      shelf,
      el("button", { type: "button", class: "more", hidden: true, onclick: () => load(true) }, "Afficher plus de sets"),
      el("p", { class: "row note search-state" }),
      el("p", { class: "note" }, "Photos et fiches : Rebrickable. Photos manquantes : BrickLink, Brickset et Google Livres, sinon le contenu du set. Usage personnel.")),
    viewer,
  );
  drawSearch(overview);
}

async function show() {
  if (shelf) {
    loadCatalog().then(drawSearch).catch(() => {});
    return;
  }
  try {
    build(await loadCatalog());
    await load();
  } catch (error) {
    root.replaceChildren(el("div", { class: "wide" }, el("h1", {}, "Tous les sets LEGO"),
      el("p", { class: "error" }, error.message),
      el("div", { class: "row" },
        action("Télécharger le catalogue", "Lancé, reviens ici dans quelques minutes", () => startRepair("catalog")),
        el("button", { type: "button", onclick: show }, "Réessayer"))));
  }
}

export default {
  id: "sets",
  label: "Sets LEGO",
  mount(element) {
    root = element;
    viewer = el("dialog", {
      class: "viewer",
      // Un clic hors de la fiche la ferme.
      onclick: ({ target }) => target === viewer && viewer.close(),
      onkeydown: onKey,
    });
  },
  keepsPlace: true,
  show,
  hide: () => viewer.open && viewer.close(),
};
