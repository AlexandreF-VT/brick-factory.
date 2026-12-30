// Suivi de l'imprimante : avancement, file, plateaux restants par set, bobines d'ABS.
// Rien ne part d'ici sans une validation faite avec le code d'Alexandre, sur la page du plateau.
import "./printer.css";
import { loadPrinter, request, send } from "../api.js";
import { costText, offerLine } from "../shopping.js";
import { alertsBlock, costsBlock, nightBlock, qualityBlock, ratingForm, ratingText } from "./printer-more.js";
import { count, date, duration, el, plural, sentence } from "../dom.js";

const API = "/api/workshop";
const TICK_MS = 3000;
const REFRESH_TICKS = 5; // état complet toutes les 15 s, ou dès que l'imprimante change

let root = null;
let open = false;
let timer = 0;
let ticks = 0;
let state = null;
let colors = [];
let error = "";
let stopping = false;
let rating = null; // impression en train d'être notée
const drawn = {}; // contenu déjà affiché de chaque bloc
const blocks = {};

const plateUrl = (line) => `#modele/${line.project}/${line.version}/plates/${line.plate}`;
const grams = (value) => `${count(Math.round(value))} g`;

const swatch = (color) => {
  const node = el("span", { class: "printer-swatch", "aria-hidden": "true" });
  node.style.backgroundColor = color ?? "transparent";
  return node;
};

async function act(action) {
  error = "";
  try {
    state = await action();
  } catch (failure) {
    error = failure.message;
  }
  draw();
}

const button = (label, action, props = {}) =>
  el("button", { type: "button", onclick: () => act(action), ...props }, label);

// Un bloc n'est redessiné que s'il a changé, et jamais pendant qu'on y écrit.
function block(name, data, content) {
  const key = JSON.stringify(data);
  const target = blocks[name];
  const typing = target.contains(document.activeElement) && document.activeElement.matches("input[type=number], input[type=time], input[type=text]");
  if (drawn[name] === key || typing) return;
  const focused = document.activeElement?.id;
  drawn[name] = key;
  target.replaceChildren(...content().flat().filter(Boolean));
  if (focused && !document.activeElement?.id) document.getElementById(focused)?.focus();
}

function draw() {
  if (!state) return;
  blocks.error.textContent = sentence(error);
  blocks.error.hidden = !error;
  const next = state.queue.find((line) => line.state !== "printing");
  block("now", [state.printer, stopping, next], () => printerNow(state.printer, next));
  block("queue", [state.queue, state.queue_seconds, state.spool_changes, state.filament], drawQueue);
  block("night", [state.night, state.queue, state.printer.state], () => nightBlock(state, act));
  block("sets", [state.projects, state.queue], drawSets);
  block("filament", [state.filament, colors], drawFilament);
  block("history", [state.history, rating], drawHistory);
  block("quality", state.quality, () => qualityBlock(state, act));
  block("alerts", state.alerts, () => alertsBlock(state, act));
  block("costs", state.preferences, () => costsBlock(state, act));
}

// --- Maintenant -----------------------------------------------------------------------

function printerNow(printer, next) {
  const { state: status, current, progress, remaining_s, nozzle_temp_c, errors } = printer;
  const name = printer.adapter === "simulated" ? "Imprimante simulée" : "Imprimante X2D";
  const what = current ? `${current.name}, plateau ${current.plate}` : "";
  const busy = ["preparing", "printing", "paused"].includes(status);
  const title = {
    idle: "Libre",
    preparing: `Chauffe pour ${what}`,
    printing: `Imprime ${what}`,
    paused: `En pause : ${what}`,
    finished: `Terminé : ${what}`,
    error: `Arrêtée : ${what}`,
    offline: "Injoignable",
  }[status];
  const facts = {
    preparing: `Buse à ${count(nozzle_temp_c ?? 0)} °C.`,
    printing: `${Math.round(progress * 100)} %, reste ${duration(remaining_s ?? 0)}${printer.adapter === "simulated" ? "" : `, fin vers ${endTime(remaining_s)}`}.`,
    paused: `${Math.round(progress * 100)} %.`,
    finished: "Retire les pièces avant de lancer la suite.",
  }[status];
  return [
    el("p", { class: "note" }, name),
    el("h2", {}, title),
    busy ? el("progress", { max: 1, value: progress, "aria-label": "Avancement" }) : null,
    facts && el("p", {}, facts),
    ...errors.map((text) => el("p", { class: "error" }, sentence(text))),
    printer.adapter === "simulated"
      ? el("p", { class: "note" }, "Rien n'est réellement imprimé : tout se passe en accéléré.")
      : null,
    busy ? stopControl() : nextStep(next),
  ];
}

const endTime = (seconds) =>
  new Date(Date.now() + (seconds ?? 0) * 1000).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });

function stopControl() {
  const ask = (value) => {
    stopping = value;
    draw();
  };
  if (!stopping) return el("button", { type: "button", id: "printer-stop", onclick: () => ask(true) }, "Arrêter l'impression");
  return el(
    "div",
    { class: "row" },
    el("span", {}, "Les pièces commencées seront perdues."),
    button("Arrêter pour de bon", async () => {
      stopping = false;
      return send(`${API}/stop`, "POST");
    }, { id: "printer-stop" }),
    el("button", { type: "button", onclick: () => ask(false) }, "Continuer l'impression"),
  );
}

// Ce qu'il y a à faire pour que le prochain plateau parte.
function nextStep(line) {
  if (!line) return null;
  const what = `${line.name}, plateau ${line.plate}`;
  if (line.state === "ready") {
    return el(
      "form",
      {
        class: "printer-next",
        onsubmit: (event) => {
          event.preventDefault();
          act(() => send(`${API}/queue/${line.id}/send`, "POST", { bed_is_clear: true }));
        },
      },
      el("p", {}, `Ensuite : ${what}, en ABS ${line.color}.`),
      el(
        "label",
        { class: "row" },
        el("input", { type: "checkbox", required: true, id: "printer-clear" }),
        `Le plateau est vide et propre, et la bobine ${line.color} est en place`,
      ),
      el("button", { type: "submit", class: "primary" }, "Lancer l'impression"),
    );
  }
  return el("div", { class: "printer-next" }, el("p", {}, `Ensuite : ${what}.`), lineAction(line, "button primary"));
}

function lineAction(line, look = "button") {
  if (line.state === "to_approve") return el("a", { class: look, href: plateUrl(line) }, "Voir et valider");
  if (line.state === "unsliced") {
    return line.slicing
      ? el("span", { class: "note", role: "status" }, "Découpe en cours…")
      : button("Découper", () => send(`${API}/queue/${line.id}/slice`, "POST"));
  }
  return null;
}

// --- File -------------------------------------------------------------------------------

const STATES = {
  printing: "En cours",
  ready: "Validé, prêt à lancer",
  to_approve: "À valider",
  unsliced: "Pas encore découpé",
  changed: "Refait depuis : retire-le, puis rajoute-le",
};

function drawQueue() {
  const { queue } = state;
  const ids = queue.map((line) => line.id);
  const move = (index, by) => {
    const order = [...ids];
    [order[index], order[index + by]] = [order[index + by], order[index]];
    return () => send(`${API}/queue`, "PUT", { entries: order });
  };
  const waiting = queue.filter((line) => line.state !== "printing").length;
  const { now: spools, best } = state.spool_changes;
  return [
    el("h2", {}, "File d'impression"),
    queue.length
      ? el(
          "p",
          { class: "note" },
          `${plural(waiting, "plateau", "plateaux")} en attente` +
            (waiting ? `, environ ${duration(state.queue_seconds)}${state.queue_complete ? "" : " sans ceux qui restent à découper"}.` : "."),
        )
      : el("p", { class: "note" }, "La file est vide. Ajoute les plateaux d'un projet ci-dessous."),
    queue.length
      ? el(
          "ol",
          { class: "box printer-list" },
          queue.map((line, index) => {
            const change = index && line.color_code !== queue[index - 1].color_code && line.color;
            return el(
              "li",
              {},
              change ? el("p", { class: "printer-spool" }, `Changer de bobine : ${line.color}`) : null,
              el(
                "div",
                { class: "printer-line" },
                swatch(line.color_value),
                el(
                  "div",
                  {},
                  el("a", { href: plateUrl(line) }, `${line.name}, plateau ${line.plate}`),
                  el(
                    "p",
                    { class: "note" },
                    [
                      STATES[line.state],
                      line.failed ? "la dernière impression a échoué" : "",
                      line.seconds ? duration(line.seconds) : "",
                      line.grams ? grams(line.grams) : "",
                    ]
                      .filter(Boolean)
                      .join(", "),
                  ),
                  line.error ? el("p", { class: "error" }, sentence(line.error)) : null,
                ),
                el(
                  "div",
                  { class: "printer-moves" },
                  line.state === "printing" ? null : lineAction(line),
                  button("↑", move(index, -1), {
                    id: `up-${line.id}`,
                    disabled: index === 0,
                    "aria-label": `Monter ${line.name}, plateau ${line.plate}`,
                  }),
                  button("↓", move(index, 1), {
                    id: `down-${line.id}`,
                    disabled: index === queue.length - 1,
                    "aria-label": `Descendre ${line.name}, plateau ${line.plate}`,
                  }),
                  button("Retirer", () => send(`${API}/queue/${line.id}`, "DELETE")),
                ),
              ),
            );
          }),
        )
      : null,
    spools > best
      ? button(`Regrouper par couleur : ${plural(best, "changement")} de bobine au lieu de ${spools}`, () => send(`${API}/queue`, "PUT", { by_color: true }), { id: "printer-group" })
      : null,
  ];
}

// --- Plateaux restants ----------------------------------------------------------------------

function drawSets() {
  const unfinished = state.projects.filter((p) => p.left.length);
  const queued = (p) => new Set(state.queue.filter((q) => q.project === p.project && q.version === p.version).map((q) => q.plate));
  return [
    el("h2", {}, "Pour finir tes projets"),
    unfinished.length
      ? el(
          "ul",
          { class: "box printer-list" },
          unfinished.map((p) => {
            const already = queued(p);
            const missing = p.left.filter((plate) => !already.has(plate.number)).length;
            return el(
              "li",
              { class: "printer-set" },
              el("h3", {}, el("a", { href: `#modele/${p.project}/${p.version}/plates/${p.left[0].number}` }, p.name)),
              el("progress", { max: p.plates, value: p.done, "aria-label": `Plateaux imprimés pour ${p.name}` }),
              el(
                "p",
                {},
                `${p.done} sur ${plural(p.plates, "plateau", "plateaux")}. Reste ` +
                  [p.sliced ? duration(p.seconds_left) : "", grams(p.grams_left)].filter(Boolean).join(" et ") +
                  ".",
              ),
              el("p", { class: "note" }, `Coût du modèle entier : ${costText(p.cost)}.`),
              p.outdated
                ? el("p", { class: "error" }, "Préparé avant tes derniers réglages d'emboîtement. Demande à Claude de refaire les plateaux.")
                : null,
              missing
                ? button(
                    missing === p.left.length ? "Mettre dans la file" : `Ajouter les ${missing} autres`,
                    () => send(`${API}/queue`, "POST", { project: p.project, version: p.version }),
                  )
                : el("p", { class: "note" }, "Tout est dans la file."),
            );
          }),
        )
      : el("p", { class: "note" }, "Aucun plateau en attente."),
  ];
}

// --- Bobines ---------------------------------------------------------------------------------

function drawFilament() {
  const setStock = (code, value, add = false) => () => send(`${API}/filament`, "POST", { color: code, grams: value, add });
  const known = new Set(state.filament.map((f) => f.color_code));
  const choice = el(
    "select",
    { "aria-label": "Couleur de la bobine" },
    colors.filter((c) => !known.has(c.code)).map((c) => el("option", { value: c.code }, sentence(c.name))),
  );
  return [
    el("h2", {}, "Bobines d'ABS"),
    state.filament.length
      ? el(
          "ul",
          { class: "box printer-list" },
          state.filament.map((f) =>
            el(
              "li",
              { class: "printer-line" },
              swatch(f.color_value),
              el(
                "div",
                {},
                el("strong", {}, sentence(f.color)),
                f.missing_queue
                  ? el("p", { class: "error" }, `Il manque ${grams(f.missing_queue)} pour la file.`)
                  : f.missing
                    ? el("p", { class: "note" }, `${f.queue ? "Assez pour la file, mais il" : "Il"} manque ${grams(f.missing)} pour finir tous tes projets.`)
                    : el("p", { class: "note" }, f.all ? `${grams(f.all)} à utiliser.` : "Aucun plateau en attente."),
                offerLine("À acheter", f.buy.buy),
                offerLine("En Bambu Lab", f.buy.bambu),
              ),
              el(
                "div",
                { class: "printer-moves" },
                el(
                  "label",
                  { class: "row" },
                  el("input", {
                    type: "number",
                    min: "0",
                    step: "1",
                    value: f.stock,
                    "aria-label": `Grammes d'ABS ${f.color} en stock`,
                    onchange: ({ target }) => {
                      if (target.value === "" || !target.checkValidity()) return;
                      const value = Number(target.value);
                      target.blur();
                      act(setStock(f.color_code, value));
                    },
                  }),
                  "g",
                ),
                button("+ 1 kg", setStock(f.color_code, 1000, true), { "aria-label": `Ajouter une bobine de 1 kg, ${f.color}` }),
              ),
            ),
          ),
        )
      : null,
    el(
      "div",
      { class: "row" },
      choice,
      el("button", { type: "button", onclick: () => act(setStock(Number(choice.value), 1000, true)) }, "Ajouter une bobine de 1 kg"),
    ),
    el("p", { class: "note" }, "Une impression réelle réussie se déduit toute seule. Une impression simulée n'y touche pas."),
  ];
}

// --- Historique ------------------------------------------------------------------------------

function drawHistory() {
  if (!state.history.length) return [];
  const told = { done: "réussie", failed: "échouée", running: "en cours" };
  return [
    el("h2", {}, "Dernières impressions"),
    el(
      "ul",
      { class: "printer-history" },
      state.history.map((h) =>
        el(
          "li",
          {},
          el("span", {}, `${h.name}, plateau ${h.plate}`),
          el("span", { class: h.result === "failed" ? "error" : "note" }, `${sentence(told[h.result] ?? h.result)}${h.printer === "simulated" ? " (simulée)" : ""}`),
          el("span", { class: "note" }, date(h.started_at)),
          h.result === "running"
            ? null
            : el(
                "div",
                { class: "printer-rate" },
                h.rating && rating !== h.id ? el("span", {}, ratingText(h.rating, state.quality.defects)) : null,
                rating === h.id
                  ? ratingForm(h, state.quality.defects, act, () => {
                      rating = null;
                      draw();
                    })
                  : el(
                      "button",
                      {
                        type: "button",
                        id: `rate-${h.id}`,
                        "aria-label": `${h.rating ? "Changer la note de" : "Noter"} ${h.name}, plateau ${h.plate}`,
                        onclick: () => {
                          rating = h.id;
                          draw();
                        },
                      },
                      h.rating ? "Changer la note" : "Noter",
                    ),
              ),
        ),
      ),
    ),
  ];
}

// --- Suivi ------------------------------------------------------------------------------------

async function refresh() {
  try {
    if (!colors.length) colors = await request(`${API}/colors`);
    state = await request(`${API}/overview`);
    draw();
  } catch (failure) {
    error = failure.message;
    if (state) draw();
    else {
      blocks.error.textContent = sentence(error);
      blocks.error.hidden = false;
    }
  }
}

async function tick() {
  clearTimeout(timer);
  // Fenêtre réduite ou cachée : rien à montrer, on relit tout au retour.
  if (document.hidden) {
    document.addEventListener("visibilitychange", () => open && tick(), { once: true });
    return;
  }
  ticks += 1;
  try {
    const printer = await loadPrinter();
    const slicing = state?.queue.some((line) => line.slicing);
    if (!state || slicing || printer.state !== state.printer.state || ticks % REFRESH_TICKS === 0) await refresh();
    else {
      state.printer = { ...state.printer, ...printer };
      draw();
    }
  } catch {
    // Moteur arrêté : le bandeau de l'app le dit déjà.
  }
  clearTimeout(timer);
  if (open) timer = setTimeout(tick, TICK_MS);
}

export default {
  id: "imprimante",
  label: "Imprimante",
  mount(element) {
    root = element;
    const make = (name, tag = "section", props = {}) => (blocks[name] = el(tag, { class: "printer-block", ...props }));
    root.replaceChildren(
      el(
        "div",
        { class: "wide" },
        el("h1", {}, "Imprimante"),
        make("error", "p", { class: "error", role: "alert", hidden: true }),
        make("now", "section", { class: "box printer-now" }),
        make("queue"),
        make("night"),
        make("sets"),
        make("filament"),
        make("history"),
        make("quality"),
        make("alerts"),
        make("costs"),
      ),
    );
  },
  show() {
    open = true;
    error = "";
    stopping = false;
    rating = null;
    refresh();
    clearTimeout(timer);
    timer = setTimeout(tick, TICK_MS);
  },
  hide() {
    open = false;
    clearTimeout(timer);
  },
};
