// Petits outils partagés par toutes les pages.

const number = new Intl.NumberFormat("fr-FR");
const moment = new Intl.DateTimeFormat("fr-FR", { dateStyle: "long", timeStyle: "short" });
const relative = new Intl.RelativeTimeFormat("fr-FR", { numeric: "auto" });

// el("button", { type: "button", onclick: … }, "Texte", autreElement)
// Une propriété nulle est ignorée ; `class`, `for`, `role`, `aria-…` et `data-…` sont des attributs.
export function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(props)) {
    if (value === null || value === undefined) continue;
    if (name in node) node[name] = value;
    else node.setAttribute(name, value);
  }
  node.append(...children.flat(Infinity).filter((child) => child !== null && child !== undefined));
  return node;
}

export const count = (value) => number.format(value);

export const plural = (value, word, many = `${word}s`) =>
  `${number.format(value)} ${value > 1 ? many : word}`;

export const sentence = (text) => (text ? text[0].toUpperCase() + text.slice(1) : "");

export function duration(seconds) {
  const minutes = Math.max(1, Math.round(seconds / 60));
  const [days, hours] = [Math.floor(minutes / 1440), Math.floor((minutes % 1440) / 60)];
  if (days) return `${days}\u00a0j ${hours}\u00a0h`;
  return hours ? `${hours}\u00a0h\u00a0${String(minutes % 60).padStart(2, "0")}` : `${minutes}\u00a0min`;
}

export const date = (iso) => (iso ? moment.format(new Date(iso)) : "");

// « il y a 3 heures », « hier »…
export function ago(iso) {
  const minutes = Math.round((new Date(iso) - Date.now()) / 60000);
  if (Math.abs(minutes) < 1) return "à l'instant";
  if (Math.abs(minutes) < 60) return relative.format(minutes, "minute");
  if (Math.abs(minutes) < 1440) return relative.format(Math.round(minutes / 60), "hour");
  return relative.format(Math.round(minutes / 1440), "day");
}

// Copie un texte. Le WebKit de l'app n'autorise pas toujours l'accès direct au presse-papiers.
export async function copy(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const area = el("textarea", { value: text, class: "offscreen" });
    document.body.append(area);
    area.select();
    const done = document.execCommand("copy");
    area.remove();
    return done;
  }
}
