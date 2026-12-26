// Calibration assistée : préparer une plaque, noter chaque éprouvette, corriger les réglages.
import "./calibration.css";
import { request, send } from "../api.js";
import { date, el, plural, sentence } from "../dom.js";
import { go } from "../router.js";

const API = "/api/workshop/calibration";
const FEELS = [
  ["trop_lache", "Trop lâche"],
  ["un_peu_lache", "Un peu lâche"],
  ["parfait", "Parfait"],
  ["un_peu_serre", "Un peu serré"],
  ["trop_serre", "Trop serré"],
];

let root = null;
let shown = ""; // plaque à l'écran, « projet/version », ou vide pour la liste
let timer = 0;
let colors = [];
let error = "";
let confirmed = false; // « vraiment imprimées », coché par Alexandre

const mm = (value) => `${value > 0 ? "+" : ""}${value.toLocaleString("fr-FR", { maximumFractionDigits: 3 })} mm`;

// Redessine sans perdre la place dans la page ni l'élément actif.
function draw(...content) {
  const [scroll, focused] = [root.scrollTop, document.activeElement?.id];
  root.replaceChildren(el("div", { class: "wide" }, ...content));
  root.scrollTop = scroll;
  if (focused) document.getElementById(focused)?.focus();
}

const alertLine = () => (error ? el("p", { class: "error", role: "alert" }, sentence(error)) : null);

async function attempt(action, redraw) {
  error = "";
  try {
    return await action();
  } catch (failure) {
    error = failure.message;
    await redraw();
    return null;
  }
}

// --- Liste des plaques ------------------------------------------------------------

async function showList() {
  let state;
  try {
    state = await request(API);
    if (!colors.length) colors = await request("/api/workshop/colors");
  } catch (failure) {
    if (!shown) draw(el("p", { class: "error" }, sentence(failure.message)));
    return;
  }
  if (shown) return;
  draw(
    el(
      "div",
      { class: "calibration-intro" },
      el("h1", {}, "Calibration"),
      el(
        "p",
        {},
        "Imprime une plaque d'éprouvettes, essaie chacune avec une vraie brique LEGO et note " +
          "comment elle s'emboîte. Les réglages se corrigent d'après tes notes.",
      ),
    ),
    activeBox(state),
    startForm(state),
    el(
      "section",
      { class: "calibration-block" },
      el("h2", {}, "Tes plaques"),
      state.runs.length
        ? el("ul", { class: "box calibration-runs" }, state.runs.map(runRow))
        : el("p", { class: "note" }, "Aucune pour l'instant. Commence par M1, elle règle les tenons et les tubes."),
    ),
  );
}

function activeBox(state) {
  return el(
    "section",
    { class: "box calibration-active" },
    el("h2", {}, state.active ? `Réglages en service : ABS ${state.active_color ?? ""}` : "Réglages de départ"),
    el(
      "p",
      { class: "note" },
      state.active
        ? "Toutes les nouvelles pièces sont préparées avec ces réglages."
        : "Aucune calibration en service : l'emboîtement n'est pas garanti.",
    ),
    state.active &&
      el(
        "button",
        {
          type: "button",
          id: "calibration-reset",
          onclick: async () => {
            await attempt(() => send(`${API}/active`, "DELETE"), showList);
            showList();
          },
        },
        "Revenir aux réglages de départ",
      ),
  );
}

function startForm(state) {
  // Une plaque préparée mais pas encore notée reste la prochaine à faire.
  const tried = new Set(state.runs.filter((run) => run.rated).map((run) => run.model));
  const proposed = state.models.find((m) => !tried.has(m.model)) ?? state.models[0];
  const form = el(
    "form",
    {
      class: "calibration-block",
      onsubmit: async (event) => {
        event.preventDefault();
        const data = new FormData(form);
        const button = form.querySelector(".primary");
        button.disabled = true;
        const made = await attempt(
          () => send(API, "POST", { model: data.get("model"), color: Number(data.get("color")), fine: data.has("fine") }),
          showList,
        );
        if (made) go("calibration", `${made.project}/${made.version}`);
      },
    },
    el("h2", {}, "Préparer une plaque"),
    el(
      "fieldset",
      { class: "calibration-models" },
      el("legend", { class: "offscreen" }, "Plaque"),
      state.models.map((m) =>
        el(
          "label",
          { class: "box" },
          el("input", { type: "radio", name: "model", value: m.model, checked: m === proposed }),
          el("strong", {}, m.model),
          el("span", {}, m.title),
        ),
      ),
    ),
    el(
      "div",
      { class: "row" },
      el(
        "label",
        { class: "row" },
        "Couleur de l'ABS",
        el(
          "select",
          { name: "color" },
          colors.map((c) => el("option", { value: c.code, selected: c.name === (state.active_color ?? "gris clair") }, sentence(c.name))),
        ),
      ),
      el(
        "label",
        { class: "row" },
        el("input", { type: "checkbox", name: "fine" }),
        "Série fine, autour des réglages déjà trouvés",
      ),
      el("button", { type: "submit", class: "primary" }, "Préparer la plaque"),
    ),
    alertLine(),
  );
  return form;
}

const swatch = (color) => {
  const node = el("span", { class: "calibration-swatch", "aria-hidden": "true" });
  node.style.backgroundColor = color;
  return node;
};

function runRow(run) {
  return el(
    "li",
    {},
    swatch(run.color_value),
    el(
      "a",
      { href: `#calibration/${run.project}/${run.version}` },
      `${run.model}${run.fine ? " fine" : ""}, ABS ${run.color}`,
    ),
    el("span", { class: "note" }, date(run.created_at)),
    el("span", { class: "calibration-count" }, `${run.rated} sur ${run.coupons} notées`),
  );
}

// --- Une plaque ---------------------------------------------------------------------

const runUrl = () => `${API}/${shown.split("/").map(encodeURIComponent).join("/")}`;

async function showRun() {
  clearTimeout(timer);
  const mine = shown;
  let run;
  try {
    run = await request(runUrl());
  } catch (failure) {
    if (mine === shown) draw(back(), el("p", { class: "error" }, sentence(failure.message)));
    return;
  }
  if (mine === shown) drawRun(run);
}

const back = () => el("a", { href: "#calibration" }, "Toutes les plaques");

function drawRun(run) {
  clearTimeout(timer);
  if (run.work.status === "running") timer = setTimeout(showRun, 2000);
  draw(
    el(
      "div",
      { class: "calibration-intro" },
      back(),
      el("h1", {}, `Plaque ${run.model}${run.fine ? " fine" : ""}, ABS ${run.color}`),
      el("p", {}, `${run.title}. Préparée le ${date(run.created_at)}.`),
    ),
    printBox(run),
    alertLine(),
    ...run.series.map((series) => seriesBox(run, series)),
    resultBox(run),
  );
}

function printBox(run) {
  const { status, stage, done, total } = run.work;
  if (status === "running") {
    return el(
      "section",
      { class: "box calibration-print", role: "status" },
      el("h2", {}, stage === "découpe" ? "Découpe du plateau…" : "Préparation des éprouvettes…"),
      total ? el("progress", { max: total, value: done }) : null,
      el("p", { class: "note" }, "Quelques minutes. Tu peux quitter cette page."),
    );
  }
  const made = run.plates.length && run.plates.every((p) => p.done);
  const links = run.plates.map((p) =>
    el(
      "a",
      { class: "button", href: `#modele/${run.project}/${run.version}/plates/${p.number}` },
      `${p.seconds ? "Voir et valider" : "Voir"} le plateau${run.plates.length > 1 ? ` ${p.number}` : ""}`,
    ),
  );
  return el(
    "section",
    { class: "box calibration-print" },
    el("h2", {}, made ? "Plaque imprimée" : "À imprimer"),
    status === "failed" ? el("p", { class: "error" }, sentence(run.work.error)) : null,
    ...run.plates.filter((p) => p.error).map((p) => el("p", { class: "error" }, sentence(p.error))),
    made && run.printed === "simulated"
      ? el("p", {}, "En simulation seulement : ces éprouvettes n'existent pas. Tes notes serviront d'essai.")
      : null,
    made
      ? null
      : el(
          "p",
          { class: "note" },
          "Valide le plateau avec ton code, puis lance-le depuis la page Imprimante. Attends que les pièces soient froides avant de les essayer.",
        ),
    el(
      "div",
      { class: "row" },
      links,
      !made && run.plates.length
        ? el(
            "button",
            {
              type: "button",
              onclick: async () => {
                const body = { project: run.project, version: run.version };
                if (await attempt(() => send("/api/workshop/queue", "POST", body), showRun)) go("imprimante");
              },
            },
            "Mettre dans la file",
          )
        : null,
    ),
  );
}

async function save(run, rating) {
  const mine = shown;
  const next = await attempt(() => send(`${runUrl()}/ratings`, "POST", { ratings: [rating] }), showRun);
  if (next && mine === shown) drawRun(next);
}

function seriesBox(run, series) {
  const head = el(
    "div",
    { class: "calibration-head" },
    el("h2", {}, series.label),
    el("span", { class: "note" }, `${series.rated} sur ${series.total}`),
  );
  const same = series.variable !== "shape";
  return el(
    "section",
    { class: "box calibration-series" },
    head,
    same ? el("p", {}, series.test) : null,
    el(
      "div",
      { class: "calibration-coupons" },
      series.coupons.map((coupon) => (series.variable === "shrink" ? sizeRow(run, coupon) : feelRow(run, coupon))),
    ),
    el(
      "p",
      { class: series.verdict === "found" ? "calibration-told good" : "calibration-told", role: "status" },
      series.told,
    ),
  );
}

function feelRow(run, coupon) {
  return el(
    "div",
    { class: "calibration-coupon", role: "group", "aria-label": `Éprouvette ${coupon.code}` },
    el("strong", {}, coupon.code),
    el(
      "div",
      { class: "calibration-scale" },
      FEELS.map(([feel, label]) =>
        el(
          "button",
          {
            type: "button",
            id: `feel-${coupon.code}-${feel}`,
            "data-feel": feel,
            "aria-pressed": String(coupon.feel === feel),
            // Un deuxième clic efface la note.
            onclick: () => save(run, { code: coupon.code, feel: coupon.feel === feel ? null : feel }),
          },
          label,
        ),
      ),
    ),
    coupon.test ? el("span", { class: "note" }, coupon.name) : null,
  );
}

function sizeRow(run, coupon) {
  const [length, width] = coupon.wanted_mm;
  const field = (key, label, wanted) =>
    el(
      "label",
      { class: "row" },
      `${label}, ${wanted.toLocaleString("fr-FR")} mm attendus`,
      el("input", {
        type: "number",
        id: `size-${coupon.code}-${key}`,
        step: "0.01",
        min: "1",
        max: "299",
        value: coupon[key] ?? "",
        onchange: ({ target }) =>
          save(run, {
            code: coupon.code,
            length_mm: coupon.length_mm,
            width_mm: coupon.width_mm,
            [key]: target.value === "" ? null : Number(target.value),
          }),
      }),
    );
  return el(
    "div",
    { class: "calibration-coupon", role: "group", "aria-label": `Éprouvette ${coupon.code}` },
    el("strong", {}, coupon.code),
    el("div", { class: "row" }, field("length_mm", "Longueur", length), field("width_mm", "Largeur", width)),
  );
}

function resultBox(run) {
  const { profile, next } = run;
  const needsWord = run.printed !== "real";
  const lines = profile.offsets.map((o) => el("li", { title: o.meaning }, el("span", {}, o.label), el("strong", {}, mm(o.mm))));
  lines.push(
    el(
      "li",
      {},
      el("span", {}, "Retrait compensé"),
      el("strong", {}, `${profile.shrink_percent.toLocaleString("fr-FR")} %`),
    ),
  );
  return el(
    "section",
    { class: "box calibration-result" },
    el("h2", {}, `Réglages pour l'ABS ${run.color}`),
    profile.ready
      ? el("ul", { class: "calibration-offsets" }, lines)
      : el("p", { class: "note" }, "Note au moins trois éprouvettes d'une série pour obtenir un premier réglage."),
    profile.active
      ? el("p", { class: "good" }, "En service : changer une note corrige aussitôt les prochaines pièces.")
      : null,
    profile.ready && !profile.active
      ? el(
          "form",
          {
            class: "calibration-apply",
            onsubmit: async (event) => {
              event.preventDefault();
              const done = await attempt(
                () => send(`${runUrl()}/apply`, "POST", { really_printed: confirmed || !needsWord }),
                showRun,
              );
              if (done) drawRun(done);
            },
          },
          needsWord
            ? el(
                "label",
                { class: "row" },
                el("input", {
                  type: "checkbox",
                  id: "calibration-real",
                  required: true,
                  checked: confirmed,
                  onchange: ({ target }) => (confirmed = target.checked),
                }),
                "J'ai vraiment imprimé ces éprouvettes et je les ai essayées avec des LEGO",
              )
            : null,
          el("button", { type: "submit", class: "primary", id: "calibration-use" }, "Utiliser ces réglages"),
        )
      : null,
    next
      ? el(
          "div",
          { class: "calibration-next" },
          el("p", {}, next.why),
          el(
            "button",
            {
              type: "button",
              onclick: async ({ target }) => {
                target.disabled = true;
                const color = colors.find((c) => c.name === run.color)?.code ?? run.color;
                const made = await attempt(
                  () => send(API, "POST", { model: next.model, fine: next.fine, color }),
                  showRun,
                );
                if (made) go("calibration", `${made.project}/${made.version}`);
              },
            },
            `Préparer la plaque ${next.model}${next.fine ? " fine" : ""}`,
          ),
        )
      : null,
  );
}

export default {
  id: "calibration",
  label: "Calibration",
  mount(element) {
    root = element;
  },
  show(argument) {
    if (argument !== shown) confirmed = false;
    shown = argument;
    error = "";
    if (shown) showRun();
    else showList();
  },
  hide() {
    clearTimeout(timer);
  },
};
