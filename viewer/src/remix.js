// Page Modèle : essayer d'autres couleurs, comparer trois versions, refaire avec les pièces
// en stock, faire bouger. Chaque demande crée une version ; celle affichée reste.
import "./remix.css";
import {
  forgetRemix,
  keepVersion,
  loadRemix,
  loadRemixJob,
  loadVariants,
  recolor,
  startRemix,
} from "./api.js";
import { count, el, plural, sentence } from "./dom.js";
import { isShown } from "./router.js";

const WATCH_MS = 1500;
const TURN = 90; // degrés par seconde
const WORK = {
  variants: "Trois versions en fabrication",
  stock: "Recherche avec tes pièces",
  motion: "Pose du mécanisme",
};

let shown = null; // { model, stage, display, facts }
let watching = 0;
let playing = 0;
let rest = null; // remet le mécanisme et son curseur au repos

const box = () => document.getElementById("remix");
const still = (view) => shown === view;

export function hideRemix() {
  restMotion();
  rest = null;
  document.getElementById("motion-field").replaceChildren();
  clearTimeout(watching);
  shown = null;
  box().hidden = true;
  box().replaceChildren();
}

export async function showRemix(model, stage, display) {
  hideRemix();
  if (model.project === undefined || model.project.startsWith("calibration-")) return;
  const view = (shown = { model, stage, display });
  if (model.motion) showMotion(view);
  try {
    view.facts = await loadRemix(model, false);
  } catch {
    return; // le reste de la page suffit
  }
  if (!still(view)) return;
  view.status = el("div", { class: "remix-status", role: "status" });
  const loose = model.inventory?.layout === "parts";
  const refused = view.facts.refused;
  box().replaceChildren(
    ...[
      el("h3", {}, "Faire évoluer ce modèle"),
      el("p", { class: "note" }, "Chaque essai crée une nouvelle version. Celle-ci reste."),
      view.status,
      colorsPart(view),
      !refused && variantsPart(view),
      !loose && stockPart(view),
      !refused && motionPart(view),
      refused && el("p", { class: "note" }, `${sentence(refused)}.`),
    ].filter(Boolean),
  );
  box().hidden = false;
  showJob(view, view.facts.job);
}

const part = (title, ...content) =>
  el("details", { class: "remix-part" }, el("summary", {}, title), el("div", { class: "remix-body" }, content.filter(Boolean)));

const open = (view, version) =>
  view.display({ kind: "project", project: view.model.project, version, mode: "model" });

// Un bouton qui attend la réponse, et dit pourquoi si elle manque.
function action(label, run, primary = false) {
  const error = el("p", { class: "error", role: "alert", hidden: true });
  const button = el("button", {
    type: "button",
    class: primary ? "primary" : null,
    onclick: async () => {
      button.disabled = true;
      error.hidden = true;
      try {
        await run();
      } catch (failure) {
        error.textContent = sentence(failure.message);
        error.hidden = false;
      }
      button.disabled = false;
    },
  }, label);
  return [button, error];
}

// --- Couleurs : l'image change tout de suite, la version se crée au clic sur « Garder » -------

function colorsPart(view) {
  const { used, palettes, colors } = view.facts;
  const value = new Map(colors.map((c) => [c.code, c.value]));
  for (const c of used) if (!value.has(c.code)) value.set(c.code, c.value);
  let changes = {};
  const selects = new Map();
  const swatches = new Map();
  const [keep, error] = action("Garder ces couleurs", async () => {
    const asked = Object.fromEntries(Object.entries(changes).filter(([old, code]) => Number(old) !== code));
    open(view, (await recolor(view.model, { changes: asked })).version);
  }, true);
  const back = el("button", { type: "button", onclick: () => apply({}) }, "Revenir");
  const choice = el("div", { class: "row", hidden: true }, keep, back);

  const apply = (next, name = null) => {
    changes = next;
    for (const { code } of used) {
      const now = changes[code] ?? code;
      selects.get(code).value = now;
      swatches.get(code).style.backgroundColor = value.get(now);
    }
    const real = Object.entries(changes).filter(([old, code]) => Number(old) !== code);
    choice.hidden = !real.length;
    for (const button of chips.querySelectorAll("button")) {
      button.setAttribute("aria-pressed", String(button.dataset.name === name));
    }
    view.stage.tint(real.length ? Object.fromEntries(real.map(([old, code]) => [old, value.get(code)])) : null);
  };

  const chips = el("div", { class: "palettes" }, palettes.map(({ name, changes: found }) => {
    const codes = Object.fromEntries(Object.entries(found).map(([old, next]) => [old, next.code]));
    const tones = [...new Set(Object.values(found).map((next) => next.value))].slice(0, 6);
    return el("button", { type: "button", "data-name": name, "aria-pressed": "false", onclick: () => apply(codes, name) },
      el("span", { class: "tones", "aria-hidden": "true" }, tones.map(dot)), name);
  }));
  const rows = el("ul", { class: "swaps" }, used.map((c) => {
    const known = colors.some((one) => one.code === c.code) ? colors : [c, ...colors];
    const swatch = dot(c.value);
    const select = el("select", {
      "aria-label": `Remplacer ${c.name}`,
      onchange: () => apply({ ...changes, [c.code]: Number(select.value) }),
    }, known.map((one) => el("option", { value: one.code }, one.name)));
    select.value = c.code;
    selects.set(c.code, select);
    swatches.set(c.code, swatch);
    return el("li", {}, swatch, select, el("span", { class: "note" }, plural(c.count, "pièce")));
  }));
  return part("Essayer d'autres couleurs", chips, rows, choice, error);
}

function dot(color) {
  const node = el("span", { class: "swatch" });
  node.style.backgroundColor = color;
  return node;
}

// --- Travaux plus longs, suivis pendant qu'ils tournent --------------------------------------

async function launch(view, wish) {
  const job = await startRemix(view.model.project, { version: view.model.version, ...wish });
  if (still(view)) showJob(view, job);
}

function showJob(view, job) {
  clearTimeout(watching);
  const { status } = job;
  box().classList.toggle("working", status === "running");
  const forget = () => forgetRemix(view.model.project).catch(() => {});
  const lines = {
    idle: () => [],
    running: () => [
      el("p", {}, `${WORK[job.action]}…`),
      el("p", { class: "note" }, job.progress ? `${sentence(job.progress)}.` : "Tu peux continuer à regarder le modèle."),
    ],
    failed: () => [el("p", { class: "error" }, `Ça n'a pas marché : ${job.error}.`)],
    done: () => {
      if (job.version === view.model.version) {
        forget();
        return job.notes.length ? [el("ul", { class: "notes" }, job.notes.map((n) => el("li", {}, sentence(n))))] : [];
      }
      return [
        el("p", {}, job.action === "variants" ? "Les trois versions sont prêtes. Compare-les plus bas." : `La version ${job.version} est prête.`),
        job.action !== "variants" && el("button", { type: "button", class: "primary", onclick: () => open(view, job.version) }, "La voir"),
      ].filter(Boolean);
    },
  }[status]();
  view.status.replaceChildren(...lines);
  view.status.hidden = !lines.length;
  if (status === "done" && job.action === "variants") view.refreshVariants?.(true);
  if (status !== "running") return;
  watching = setTimeout(async function look() {
    if (!still(view)) return;
    if (!isShown("modele")) return (watching = setTimeout(look, WATCH_MS));
    try {
      const now = await loadRemixJob(view.model.project);
      if (still(view)) showJob(view, now);
    } catch {
      watching = setTimeout(look, WATCH_MS);
    }
  }, WATCH_MS);
}

function variantsPart(view) {
  const table = el("div", { class: "variants" });
  const [make, error] = action("Fabriquer les 3 versions", () => launch(view, { action: "variants" }));
  const node = part("Comparer trois versions",
    el("p", { class: "note" }, "Une compacte, une détaillée, et une avec le moins de pièces possible."), table, make, error);
  const cell = (row) => {
    const here = row.version === view.model.version;
    const size = row.size_mm.map((mm) => count(Math.round(mm / 10))).join(" × ");
    return el("div", { class: "variant", "data-here": here ? "yes" : null },
      el("strong", {}, sentence(row.kind)),
      el("span", {}, `${plural(row.bricks, "pièce")}${row.grams === null ? "" : `, ${count(row.grams)} g`}`),
      el("span", { class: "note" }, `${size} cm${row.fidelity == null ? "" : `, ${Math.round(row.fidelity * 100)} % fidèle`}`),
      el("span", { class: "row" },
        here ? el("span", { class: "note" }, "À l'écran") : el("button", { type: "button", onclick: () => open(view, row.version) }, "Voir"),
        here && view.model.version !== Math.max(...view.model.versions)
          ? action("Choisir celle-ci", async () => open(view, (await keepVersion(view.model.project, row.version)).version), true)
          : null));
  };
  view.refreshVariants = async (unfold = false) => {
    const rows = await loadVariants(view.model.project).catch(() => []);
    if (!still(view)) return;
    table.replaceChildren(...rows.map(cell));
    make.textContent = rows.length ? "Refaire les 3 versions" : "Fabriquer les 3 versions";
    if (rows.length && (unfold || rows.some((r) => r.version === view.model.version && r.kind !== "départ"))) node.open = true;
  };
  view.refreshVariants();
  return node;
}

function stockPart(view) {
  const { refused, stock } = view.facts;
  const text = el("p", {});
  const apart = el("input", { type: "checkbox" });
  const [make, error] = action("Refaire avec mes pièces", () => launch(view, { action: "stock", take_apart: apart.checked }));
  const tell = (facts) => {
    const free = `Tu as ${plural(facts.free_pieces, "pièce libre", "pièces libres")}.`;
    text.textContent = !facts.free_pieces
      ? "Ton stock est vide : il se remplit quand tu imprimes un plateau, ou quand tu dis à Claude ce que tu as."
      : facts.missing
        ? `${free} Il en manque ${count(facts.missing)} sur ${count(facts.pieces)} pour ce modèle tel quel.`
        : `${free} Elles suffisent déjà pour ce modèle, sans rien imprimer.`;
    make.hidden = Boolean(refused) || !facts.usable_pieces;
  };
  tell(stock);
  apart.addEventListener("change", async () => {
    const found = await loadRemix(view.model, apart.checked).catch(() => null);
    if (found && still(view)) tell(found.stock);
  });
  const others = Object.values(stock.set_aside).reduce((sum, n) => sum + n, 0);
  return part("Construire avec mes pièces", text,
    others > 0 && el("label", { class: "consent" }, apart,
      el("span", {}, `Démonter aussi mes modèles montés (${plural(others, "pièce")})`)),
    !refused && el("p", { class: "note" }, "Le modèle est redessiné avec ton stock seulement, plus petit s'il le faut, dans les couleurs que tu as."),
    make, error);
}

function motionPart(view) {
  const motor = el("input", { type: "checkbox" });
  const motorField = el("label", { class: "consent", hidden: true }, motor, el("span", {}, "Garder la place d'un petit moteur, à acheter"));
  let kind = null;
  const [make, error] = action("Le refaire avec ce mécanisme", () =>
    launch(view, { action: "motion", motion: { kind, motor: kind === "hélice" && motor.checked } }));
  make.disabled = true;
  const list = el("fieldset", { class: "mechanisms" }, el("legend", {}, "Ce qui doit bouger"),
    view.facts.mechanisms.map((one) => el("label", {},
      el("input", { type: "radio", name: "mechanism", value: one.kind, onchange: () => {
        kind = one.kind;
        make.disabled = false;
        motorField.hidden = kind !== "hélice";
      } }),
      el("span", {}, el("strong", {}, sentence(one.kind)), el("span", { class: "note" }, sentence(one.about))))));
  return part("Le faire bouger", list, motorField, make, error);
}

// --- Mécanisme : un curseur sous la 3D -------------------------------------------------------

function showMotion(view) {
  const [joint] = view.model.motion.joints;
  if (!joint) return;
  const [low, high] = joint.range ?? [0, 360];
  const slider = el("input", { type: "range", id: "motion", min: low, max: high, step: 1, value: 0 });
  const play = el("button", { type: "button" });
  let angle = 0;
  let way = 1;
  const set = (next) => {
    angle = next;
    slider.value = angle;
    view.stage.pose(joint, angle);
    document.getElementById("explode").value = 0;
  };
  const stop = () => {
    cancelAnimationFrame(playing);
    playing = 0;
    play.textContent = "Animer";
  };
  slider.addEventListener("input", () => {
    stop();
    set(Number(slider.value));
  });
  play.addEventListener("click", () => {
    if (playing) return stop();
    play.textContent = "Arrêter";
    let last = performance.now();
    playing = requestAnimationFrame(function turn(now) {
      let next = angle + (way * TURN * (now - last)) / 1000;
      last = now;
      if (!joint.range) next %= 360;
      else if (next >= high || next <= low) {
        next = Math.min(high, Math.max(low, next));
        way = next >= high ? -1 : 1;
      }
      set(next);
      playing = isShown("modele") ? requestAnimationFrame(turn) : (stop(), 0);
    });
  });
  stop();
  rest = () => {
    stop();
    if (angle) set(0);
  };
  const field = document.getElementById("motion-field");
  field.replaceChildren(el("label", { for: "motion" }, "Faire bouger"), slider, play);
  field.hidden = false;
}

export function restMotion() {
  rest?.();
}
