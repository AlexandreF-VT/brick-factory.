// Notice sur l'iPhone ou l'iPad. Tout est chargé d'un coup : le Mac peut ensuite s'endormir.
import "@fontsource-variable/rubik";
import "../style.css";
import "./notice.css";
import { request } from "../api.js";
import { Player, bagList, drawParts, partTile, recall, remember, stepNotes, toTake } from "../booklet.js";
import { sentence } from "../dom.js";
import { Stage } from "../stage.js";

const $ = (id) => document.getElementById(id);

async function start() {
  const booklet = await request("notice.json");
  if (!booklet.steps.length) throw new Error("cette notice n'existe plus, refais-la sur le Mac");
  const stage = new Stage($("scene"), () => {});
  stage.margin = 1.12; // rien n'est posé sur la scène, à part le numéro
  stage.show(await stage.load(booklet.ldraw, booklet.bricks));
  const picture = drawParts(stage, booklet.bricks, booklet);
  const place = `etape:${booklet.project}:${booklet.version}`;

  const player = new Player(stage, () => {
    const { index, step } = player;
    remember(place, index);
    const numeral = document.createElement("strong");
    numeral.textContent = step.label;
    const notes = sentence(stepNotes(booklet, index).join(", "));
    const label = document.createElement("span");
    label.textContent = notes || `${index + 1} sur ${booklet.steps.length}`;
    $("label").replaceChildren(numeral, label);
    $("take").replaceChildren(...toTake(step).map((row) => partTile(row, picture)));
    $("take").scrollLeft = $("take").scrollTop = 0;
    $("mount").classList.toggle("apart", Boolean(step.letter));
    $("range").value = index;
    $("previous").disabled = index === 0;
    $("next").disabled = player.last;
    $("play").textContent = player.playing ? "Pause" : "Lecture";
  });
  player.load(booklet.steps);

  document.title = $("title").textContent = booklet.title;
  $("pdf").href = booklet.pdf;
  $("range").max = booklet.steps.length - 1;
  $("bags-list").replaceChildren(...bagList(booklet, booklet, picture));
  $("message").hidden = true;
  $("label").hidden = $("moves").hidden = $("bags-open").hidden = $("pdf").hidden = false;

  $("previous").addEventListener("click", () => player.previous());
  $("next").addEventListener("click", () => player.next());
  $("replay").addEventListener("click", () => player.replay());
  $("play").addEventListener("click", () => player.toggle());
  $("range").addEventListener("input", ({ target }) => player.goTo(Number(target.value)));
  $("bags-open").addEventListener("click", () => {
    const sorting = $("bags").hidden;
    player.stop();
    $("bags").hidden = !sorting;
    $("mount").hidden = sorting;
    $("bags-open").textContent = sorting ? "Monter" : "Sachets";
    $("bags-open").setAttribute("aria-expanded", String(sorting));
    $("play").textContent = "Lecture";
  });
  document.addEventListener("keydown", ({ key, target }) => {
    if (target.closest("input") || $("mount").hidden) return;
    if (key === "ArrowLeft") player.previous();
    if (key === "ArrowRight") player.next();
  });

  // On reprend où on s'était arrêté.
  player.goTo(Math.min(recall(place) ?? 0, booklet.steps.length - 1));
}

start().catch((error) => {
  $("message").textContent = `Notice impossible à afficher : ${error.message}`;
});
