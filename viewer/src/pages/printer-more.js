// Suite de la page Imprimante : nuit, qualité, alertes sur l'iPhone, prix.
import { send } from "../api.js";
import { copy, count, duration, el, plural, sentence } from "../dom.js";

const API = "/api/workshop";
const time = new Intl.DateTimeFormat("fr-FR", { hour: "2-digit", minute: "2-digit" });
const day = new Intl.DateTimeFormat("fr-FR", { weekday: "long", day: "numeric", month: "long" });

const button = (label, act, action, props = {}) =>
  el("button", { type: "button", onclick: () => act(action), ...props }, label);

// Un champ de réglage : enregistré dès qu'on le quitte.
function setting(label, name, state, act, props, unit = "") {
  const value = state.preferences[name];
  return el(
    "label",
    { class: "row" },
    label,
    el("input", {
      id: `pref-${name}`,
      value: value ?? "",
      ...props,
      onchange: ({ target }) => {
        if (!target.checkValidity() || (target.value === "" && !props.placeholder)) return;
        const next = target.value === "" ? null : target.type === "number" ? Number(target.value) : target.value;
        target.blur();
        act(() => send(`${API}/preferences`, "PUT", { ...state.preferences, [name]: next }));
      },
    }),
    unit,
  );
}

// --- Nuit --------------------------------------------------------------------------------

export function nightBlock(state, act) {
  const { night, queue, printer } = state;
  if (!queue.length && !night.scheduled && !night.last) return [];
  const planned = night.scheduled && queue.find((line) => line.id === night.scheduled.entry);
  const first = night.plan.find((step) => step.night);
  const line = first && queue.find((one) => one.id === first.entry);
  const busy = ["preparing", "printing", "paused", "offline"].includes(printer.state);
  const next = night.plan[0] === first; // rien d'autre à imprimer d'ici là
  return [
    el("h2", {}, "Planning de nuit"),
    el("p", { class: "note" }, "Les longs plateaux pendant que tu dors, les courts en journée. Une nuit, un seul plateau : il faut vider l'imprimante entre deux."),
    el(
      "div",
      { class: "row" },
      setting("Coucher", "bed_time", { preferences: { ...state.preferences, bed_time: night.bed_time } }, act, { type: "time", required: true }),
      setting("Réveil", "wake_time", { preferences: { ...state.preferences, wake_time: night.wake_time } }, act, { type: "time", required: true }),
    ),
    night.last && !night.last.started
      ? el("p", { class: "error", role: "status" }, `Départ de nuit annulé : ${night.last.message}.`)
      : null,
    night.plan.length
      ? el("ol", { class: "box printer-list" }, night.plan.map((step, index) => stepLine(step, night.plan[index - 1])))
      : null,
    night.unknown
      ? el("p", { class: "note" }, `${plural(night.unknown, "plateau", "plateaux")} à découper avant de pouvoir ${night.unknown > 1 ? "les" : "le"} placer.`)
      : null,
    night.scheduled ? scheduledLine(night.scheduled, planned, act) : line && scheduleForm(line, first, { busy, next }, act),
  ];
}

function stepLine(step, before) {
  const [start, end] = [new Date(step.start), new Date(step.end)];
  const newDay = !before || day.format(new Date(before.start)) !== day.format(start);
  const swatch = el("span", { class: "printer-swatch", "aria-hidden": "true" });
  swatch.style.backgroundColor = step.color_value ?? "transparent";
  return el(
    "li",
    {},
    newDay ? el("h3", {}, sentence(day.format(start))) : null,
    el(
      "div",
      { class: "printer-line" },
      swatch,
      el(
        "div",
        {},
        el("strong", {}, `${time.format(start)} à ${time.format(end)}`),
        ` ${step.name}, plateau ${step.plate}`,
        step.change_spool ? el("p", { class: "note" }, `Changer de bobine : ${step.color}`) : null,
      ),
      el("span", { class: step.night ? "printer-night" : "note" }, step.night ? `Nuit, ${duration(step.seconds)}` : duration(step.seconds)),
    ),
  );
}

function scheduledLine(scheduled, line, act) {
  const what = line ? `${line.name}, plateau ${line.plate}` : "Plateau retiré de la file";
  return el(
    "div",
    { class: "box printer-form" },
    el("p", { role: "status" }, el("strong", {}, `Départ programmé à ${time.format(new Date(scheduled.at))}`), ` : ${what}.`),
    el("p", { class: "note" }, "Laisse le Mac allumé, branché et ouvert, et le plateau de l'imprimante vide. Au moindre doute, rien ne part."),
    button("Annuler le départ", act, () => send(`${API}/night`, "DELETE")),
  );
}

function scheduleForm(line, step, { busy, next }, act) {
  const what = `${line.name}, plateau ${line.plate}`;
  if (line.state !== "ready") {
    return el(
      "p",
      {},
      `Pour la nuit : ${what}. Valide-le d'abord avec ton code. `,
      el("a", { href: `#modele/${line.project}/${line.version}/plates/${line.plate}` }, "Voir et valider"),
    );
  }
  if (busy || !next) return el("p", { class: "note" }, `Pour la nuit : ${what}. Tu pourras programmer son départ quand l'imprimante sera vide.`);
  return el(
    "form",
    {
      class: "box printer-form",
      onsubmit: (event) => {
        event.preventDefault();
        act(() => send(`${API}/night`, "POST", { entry: line.id, bed_is_clear: true }));
      },
    },
    el("p", {}, `Pour la nuit : ${what}, vers ${time.format(new Date(step.start))}.`),
    el(
      "label",
      { class: "row" },
      el("input", { type: "checkbox", required: true, id: "night-clear" }),
      `Le plateau est vide et propre, et la bobine ${line.color} est en place`,
    ),
    el("p", { class: "note" }, "L'ABS chauffe des heures sans surveillance : garde un détecteur de fumée près de l'imprimante."),
    el("button", { type: "submit", class: "primary" }, "Programmer ce départ"),
  );
}

// --- Qualité -----------------------------------------------------------------------------

const FITS = [
  ["", "Pas essayé"],
  ["trop_lache", "Trop lâche"],
  ["un_peu_lache", "Un peu lâche"],
  ["parfait", "Parfait"],
  ["un_peu_serre", "Un peu serré"],
  ["trop_serre", "Trop serré"],
];

export function ratingText(rating, defects) {
  const known = Object.fromEntries(defects.map((d) => [d.id, d.label.toLowerCase()]));
  const fit = rating.fit && `emboîtement ${FITS.find(([id]) => id === rating.fit)[1].toLowerCase()}`;
  return [`Note : ${rating.score} sur 5`, ...rating.defects.map((id) => known[id] ?? id), fit, rating.note].filter(Boolean).join(", ");
}

export function ratingForm(print, defects, act, close) {
  const old = print.rating;
  const url = `${API}/prints/${print.id}/rating`;
  const finish = (action) => {
    act(async () => {
      const state = await action();
      close();
      return state;
    });
  };
  return el(
    "form",
    {
      class: "box printer-form",
      onsubmit: (event) => {
        event.preventDefault();
        const data = new FormData(event.target);
        finish(() =>
          send(url, "PUT", {
            score: Number(data.get("score")),
            defects: data.getAll("defect"),
            fit: data.get("fit") || null,
            note: data.get("note"),
          }),
        );
      },
    },
    el(
      "fieldset",
      {},
      el("legend", {}, "Note, de 1 (ratée) à 5 (parfaite)"),
      [1, 2, 3, 4, 5].map((score) =>
        el("label", { class: "row" }, el("input", { type: "radio", name: "score", value: score, required: true, checked: old?.score === score }), score),
      ),
    ),
    el(
      "fieldset",
      {},
      el("legend", {}, "Défauts vus"),
      defects.map((d) =>
        el("label", { class: "row" }, el("input", { type: "checkbox", name: "defect", value: d.id, checked: old?.defects.includes(d.id) ?? false }), d.label),
      ),
    ),
    el(
      "label",
      { class: "row" },
      "Emboîtement avec une vraie LEGO",
      el("select", { name: "fit" }, FITS.map(([id, label]) => el("option", { value: id, selected: (old?.fit ?? "") === id }, label))),
    ),
    el("label", { class: "printer-wide" }, "Remarque", el("input", { type: "text", name: "note", maxLength: 300, value: old?.note ?? "" })),
    print.printer === "simulated" ? el("p", { class: "note" }, "Impression simulée : cette note ne change aucun réglage.") : null,
    el(
      "div",
      { class: "row" },
      el("button", { type: "submit", class: "primary" }, "Enregistrer la note"),
      el("button", { type: "button", onclick: close }, "Fermer"),
      old ? el("button", { type: "button", onclick: () => finish(() => send(url, "DELETE")) }, "Effacer la note") : null,
    ),
  );
}

export function qualityBlock(state, act) {
  const { prints, done, rated, average, changes } = state.quality;
  return [
    el("h2", {}, "Qualité et réglages"),
    prints
      ? el("p", {}, `${done} réussies sur ${plural(prints, "impression")}` + (rated ? `, note moyenne ${count(average)} sur 5.` : ". Note-les pour affiner les réglages."))
      : el("p", { class: "note" }, "Après chaque vraie impression, donne-lui une note ci-dessus. Un même défaut vu deux fois, ou une impression ratée, corrige le réglage des plateaux suivants."),
    changes.length
      ? [
          el("ul", { class: "box printer-list" }, changes.map((c) => el("li", {}, el("strong", {}, c.defect), ` : ${c.setting}`))),
          el("p", { class: "note" }, "Ces corrections servent aux prochains plateaux préparés et découpés. Ceux qui sont déjà découpés ne changent pas."),
          button("Revenir aux réglages de départ", act, () => send(`${API}/quality`, "DELETE")),
        ]
      : null,
  ];
}

// --- Alertes -----------------------------------------------------------------------------

export function alertsBlock(state, act) {
  const { enabled, topic, error } = state.alerts;
  if (!enabled) {
    return [
      el("h2", {}, "Alertes sur l'iPhone"),
      el("p", {}, "Reçois un message à la fin d'un plateau, en cas d'échec ou de pause, avec l'app gratuite ntfy."),
      el("p", { class: "note" }, "Les messages passent par le site ntfy.sh. Ils donnent le numéro du plateau et sa couleur, jamais le nom du projet."),
      button("Activer les alertes", act, () => send(`${API}/alerts`, "POST"), { id: "alerts-on" }),
    ];
  }
  const told = el("span", { class: "note", role: "status" });
  return [
    el("h2", {}, "Alertes sur l'iPhone"),
    el(
      "ol",
      { class: "printer-steps" },
      el("li", {}, "Installe ", el("a", { href: "https://apps.apple.com/app/id1625396347", target: "_blank", rel: "noopener noreferrer" }, "ntfy"), " sur l'iPhone et accepte les notifications."),
      el("li", {}, "Dans ntfy, touche + et saisis ce nom de canal :", el("p", { class: "printer-topic" }, topic)),
      el("li", {}, "Envoie un essai d'ici."),
    ),
    el("p", { class: "note" }, "Garde ce nom pour toi : il suffit pour lire tes alertes. L'app prévient tant que le Mac est allumé et ouvert."),
    error ? el("p", { class: "error" }, sentence(error)) : null,
    el(
      "div",
      { class: "row" },
      button("Envoyer un essai", act, async () => {
        const next = await send(`${API}/alerts/test`, "POST");
        told.textContent = "Essai envoyé.";
        return next;
      }, { id: "alerts-test" }),
      el("button", {
        type: "button",
        onclick: async () => {
          told.textContent = (await copy(topic)) ? "Nom copié." : "Copie impossible : sélectionne le nom.";
        },
      }, "Copier le nom"),
      button("Couper les alertes", act, () => send(`${API}/alerts`, "DELETE")),
      told,
    ),
  ];
}

// --- Prix --------------------------------------------------------------------------------

export function costsBlock(state, act) {
  return [
    el("h2", {}, "Prix pour le calcul des coûts"),
    el(
      "div",
      { class: "printer-form box" },
      setting("Électricité", "kwh_price", state, act, { type: "number", min: "0", max: "5", step: "any", required: true }, "€ par kWh"),
      setting("Puissance moyenne en impression", "watts", state, act, { type: "number", min: "0", max: "3000", step: "any", required: true }, "W"),
      setting("Filament", "filament_price", state, act, { type: "number", min: "0.01", max: "1000", step: "any", placeholder: "auto" }, "€ par kg"),
      el("p", { class: "note" }, "Filament vide : prix de l'ABS conseillé pour chaque couleur. La puissance de départ, 450 W, est une estimation pour l'ABS : une prise qui mesure la consommation donnera la vraie."),
      el("p", { class: "note" }, "Coûts sans le port ni les ratés."),
    ),
  ];
}
