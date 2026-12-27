// Notice en 3D, commune à la page Modèle et à la page de l'iPhone ou de l'iPad :
// déroulé des étapes, vignettes des pièces, sachets.
import "./booklet.css";
import { el, plural } from "./dom.js";

const PAUSE_MS = 1600; // le temps de regarder l'étape finie, pendant la lecture

const calm = window.matchMedia("(prefers-reduced-motion: reduce)");

export class Player {
  // `onChange` : appelé à chaque changement d'étape, au début et à la fin de la lecture.
  constructor(stage, onChange) {
    this.stage = stage;
    this.onChange = onChange;
    this.steps = [];
    this.index = null;
    this.playing = false;
  }

  get step() {
    return this.steps[this.index] ?? null;
  }

  get last() {
    return this.index === this.steps.length - 1;
  }

  load(steps) {
    this.close();
    this.steps = steps;
  }

  close() {
    this.stop();
    if (this.index !== null) this.stage.closeBooklet();
    this.index = null;
  }

  stop() {
    this.playing = false;
    clearTimeout(this.timer);
  }

  goTo(index) {
    if (!this.steps[index]) return;
    this.stop();
    this.show(index, false);
  }

  previous() {
    this.goTo(this.index - 1);
  }

  next() {
    if (this.last) return;
    this.stop();
    this.show(this.index + 1, !calm.matches);
  }

  replay() {
    this.stop();
    this.show(this.index, true);
  }

  // Lecture : les étapes s'enchaînent seules, depuis celle à l'écran.
  toggle() {
    if (this.playing) {
      this.stop();
      this.onChange();
      return;
    }
    this.playing = true;
    this.show(this.last ? 0 : this.index, true);
  }

  async show(index, animate) {
    clearTimeout(this.timer);
    this.index = index;
    this.onChange();
    const done = await this.stage.showBooklet(this.step, animate);
    if (!done || !this.playing || this.index !== index) return;
    if (this.last) {
      this.stop();
      this.onChange();
    } else {
      this.timer = setTimeout(() => this.show(index + 1, true), PAUSE_MS);
    }
  }
}

const kind = (brick) => `${brick.ldraw_id}/${brick.color_code}`;

// Une vignette par sorte de pièce et par sous-ensemble ; renvoie de quoi trouver celle d'une
// ligne de liste.
export function drawParts(stage, bricks, { bags, steps }) {
  const samples = new Map();
  for (const { parts } of bags) {
    for (const { piece } of parts) samples.set(kind(bricks[piece]), [piece]);
  }
  for (const { subassembly, moves } of steps) {
    if (subassembly) samples.set(subassembly.letter, moves[0].pieces);
  }
  const drawn = stage.thumbnails([...samples.values()]);
  const pictures = new Map([...samples.keys()].map((key, rank) => [key, drawn[rank]]));
  return ({ letter, piece }) => pictures.get(letter ?? kind(bricks[piece]));
}

// Ce qu'il faut prendre pour une étape : des pièces, ou un sous-ensemble déjà monté.
export const toTake = ({ parts, subassembly }) =>
  subassembly
    ? [...parts, { ...subassembly, name: "Sous-ensemble", color: subassembly.letter }]
    : parts;

export function partTile(row, picture, tag = "li", props = {}) {
  const name = row.letter ? `${row.name} ${row.letter}` : `${row.name}, ${row.color}`;
  return el(
    tag,
    { class: "tile", title: name, ...props },
    el("img", { src: picture(row), alt: name }),
    el("span", {}, el("strong", {}, `${row.count}×`), ` ${row.color}`),
  );
}

// Où l'on est dans la notice : numéro, sous-ensemble, sachet à ouvrir.
export function stepNotes(booklet, index) {
  const step = booklet.steps[index];
  const bag = booklet.bags[step.bag - 1];
  return [
    booklet.bags.length > 1 && bag.first === index && `ouvre le sachet ${bag.number}`,
    step.letter && `sous-ensemble ${step.letter}`,
    step.letter && step.count > 1 && `à monter ${step.count} fois`,
    step.subassembly &&
      `pose le sous-ensemble ${step.subassembly.letter}` +
        (step.subassembly.count > 1 ? ` (${step.subassembly.count} fois)` : ""),
  ].filter(Boolean);
}

// Pièces de chaque sachet, à cocher en triant. Les coches restent sur cet appareil.
export function bagList(booklet, { project, version, bricks }, picture) {
  const key = `sachets:${project}:${version}`;
  const sorted = new Set(recall(key) ?? []);
  return booklet.bags.map((bag) => {
    const id = (row) => `${bag.number}/${kind(bricks[row.piece])}`;
    const state = el("span", { class: "note" });
    const update = () => {
      const left = bag.parts.filter((row) => !sorted.has(id(row)));
      const pieces = left.reduce((sum, row) => sum + row.count, 0);
      state.textContent = pieces
        ? pieces === bag.pieces
          ? plural(bag.pieces, "pièce")
          : `encore ${plural(pieces, "pièce")} sur ${bag.pieces}`
        : "trié";
      box.classList.toggle("sorted", !pieces);
    };
    const tiles = bag.parts.map((row) =>
      partTile(row, picture, "button", {
        type: "button",
        "aria-pressed": String(sorted.has(id(row))),
        onclick({ currentTarget }) {
          const now = !sorted.has(id(row));
          if (now) sorted.add(id(row));
          else sorted.delete(id(row));
          currentTarget.setAttribute("aria-pressed", String(now));
          remember(key, [...sorted]);
          update();
        },
      }),
    );
    const box = el(
      "details",
      { class: "bag", open: booklet.bags.length === 1 },
      el("summary", {}, el("strong", {}, `Sachet ${bag.number}`), " ", state),
      el("div", { class: "tiles" }, tiles),
    );
    update();
    return box;
  });
}

// Mémoire de cet appareil. Refusée (navigation privée) : la notice marche sans.
export function recall(key) {
  try {
    return JSON.parse(localStorage.getItem(key));
  } catch {
    return null;
  }
}

export function remember(key, value) {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // rien à faire
  }
}
