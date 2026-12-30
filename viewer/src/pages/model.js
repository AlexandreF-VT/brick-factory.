// Un modèle en 3D : pièces, étapes, notice, contrôles, plateaux et validations.
import "./model.css";
import {
  approve,
  approvePlate,
  createCode,
  createJourney,
  loadCheck,
  loadInstructions,
  loadLibrary,
  loadModel,
  loadPlate,
  loadPlates,
  loadPrinter,
  loadShape,
  loadShare,
  loadView,
  revoke,
  revokePlate,
  startShare,
  stopShare,
} from "../api.js";
import { Player, bagList, drawParts, stepNotes, toTake } from "../booklet.js";
import { date as format, duration, plural, sentence } from "../dom.js";
import { hideRemix, restMotion, showRemix } from "../remix.js";
import { bricksForm, printForm } from "../shape-form.js";
import { costText, shoppingList } from "../shopping.js";
import { go, isShown } from "../router.js";
import { Stage } from "../stage.js";
import { GONE, trashButton } from "../trash.js";

const $ = (id) => document.getElementById(id);
const number = new Intl.NumberFormat("fr-FR");
const percent = new Intl.NumberFormat("fr-FR", { style: "percent" });

let current = null; // modèle affiché, tel que renvoyé par l'API
let request = 0; // seule la dernière demande d'affichage compte
let expiry = 0;
let booklet = { steps: [] }; // notice de la version affichée
let tray = { plates: [] }; // plateaux d'impression de la version affichée
let plate = null; // plateau à l'écran, ou null
let watching = 0;

let stage = null; // créée à la première visite : la 3D a besoin d'une page visible
let player = null; // déroule la notice ; créé avec la scène
let picture = null; // vignette d'une pièce de la notice
let pending = null; // vue demandée par Claude, montrée à la prochaine visite

function createStage() {
  try {
    const scene = new Stage($("scene"), showSelection);
    player = new Player(scene, showPage);
    return scene;
  } catch {
    showMessage("La 3D (WebGL) n'est pas disponible dans ce navigateur. Essaie Chrome ou Safari.");
    return null;
  }
}

function showMessage(text) {
  $("message").textContent = text;
  $("message").hidden = !text;
}

async function display(view) {
  if (view.kind === "empty" || !stage) return;
  const mine = ++request;
  showMessage("Chargement…");
  try {
    const model = await loadModel(view);
    hideRemix();
    if (model.shape) {
      const shape = await loadShape(model);
      if (mine !== request) return;
      current = model;
      stage.showShape(shape);
      showMessage("");
      showPanel(model);
      showBooklet(model, null);
      showPlates(model, view.mode === "plates" ? view.plate : null);
      return;
    }
    const scene = await stage.load(model.ldraw, model.bricks);
    if (mine !== request) return;
    current = model;
    stage.explosion = view.mode === "exploded" ? 1 : 0;
    stage.show(scene, model.flat || model.inventory?.layout === "parts");
    showMessage("");
    showPanel(model);
    showCheck(model, view.mode === "defects");
    showRemix(model, stage, display);
    showBooklet(model, view.mode === "instructions" ? (view.step ?? "") : null);
    showPlates(model, view.mode === "plates" ? view.plate : null);
  } catch (error) {
    if (mine !== request) return;
    // Rien d'affiché : on ne laisse pas valider un modèle que l'écran ne montre pas.
    current = null;
    stage.clear();
    stage.render();
    $("panel").hidden = $("controls").hidden = true;
    showMessage(`Affichage impossible : ${error.message}`);
  }
}

function showPanel(model) {
  $("panel").hidden = $("controls").hidden = false;
  $("title").textContent = model.title;
  const count = plural(model.bricks.length, "pièce");
  $("summary").textContent = model.note ? `${count}. ${model.note}` : count;
  showShapePanel(model.shape);
  $("explode").value = stage.explosion;

  const step = $("step");
  step.max = model.steps;
  step.value = model.steps;
  showStep();

  showNotes("warnings", [...model.warnings, ...(model.shape?.warnings ?? [])]);
  $("bom").replaceChildren(...model.bom.map(bomRow));

  const isProject = model.project !== undefined;
  $("version-field").hidden = !isProject;
  $("approval").hidden = !isProject || Boolean(model.shape);
  const home = model.shape ? "formes" : "projets";
  $("back").href = `#${home}`;
  $("back").textContent = model.shape ? "Formes 3D" : "Mes projets";
  $("discard").replaceChildren(
    ...(isProject
      ? [trashButton({ id: model.project, name: model.title }, () => isShown("modele") && go(home))]
      : []),
  );
  if (isProject) {
    const options = [...model.versions].reverse().map((v) => new Option(v, v));
    $("version").replaceChildren(...options);
    $("version").value = model.version;
    showApproval();
  }
  showInventory(model.inventory);
}

// Forme lisse : ses cotes, puis ses deux suites. Rien de ce qui concerne des briques.
function showShapePanel(shape) {
  $("shape").hidden = !shape;
  $("selection").hidden = $("bom").parentElement.hidden = $("check").hidden = Boolean(shape);
  if (!shape) return;
  const sides = shape.size_mm.map((mm) => number.format(mm / 10)).join(" × ");
  $("summary").textContent = `Forme lisse, ${sides} cm.${shape.description ? ` ${shape.description}` : ""}`;
  $("shape-print").replaceChildren(printForm(shape));
  $("shape-bricks").replaceChildren(bricksForm(shape));
}

// Remarques repliées : leur nombre se voit, leur texte se lit au besoin.
function showNotes(id, texts) {
  const box = $(id);
  box.hidden = !texts.length;
  box.open = false;
  box.querySelector("summary").textContent = plural(texts.length, "remarque");
  box.querySelector("ul").replaceChildren(...texts.map((text) => item(sentence(text))));
}

// Notice : les mêmes étapes que le PDF, qui s'assemblent en 3D.
async function showBooklet(model, label) {
  booklet = { steps: [] };
  closeBooklet();
  player.load([]);
  $("booklet").hidden = $("bags").hidden = $("share").hidden = true;
  if (model.project === undefined) return;
  let found;
  try {
    found = await loadInstructions(model);
  } catch (error) {
    if (model !== current) return;
    $("booklet").hidden = false;
    $("booklet-open").parentElement.hidden = true;
    $("booklet-summary").textContent = `Notice illisible : ${error.message}`;
    return;
  }
  if (model !== current || !found.steps.length) return;
  booklet = found;
  player.load(found.steps);
  picture = drawParts(stage, model.bricks, found);
  $("booklet").hidden = false;
  $("booklet-open").parentElement.hidden = false;
  $("booklet-summary").textContent =
    `${plural(found.steps.length, "étape")} sur ${plural(found.pages, "page")}` +
    (found.bags.length > 1 ? `, ${plural(found.bags.length, "sachet")}.` : ".");
  $("bags").hidden = $("share").hidden = false;
  $("bags").open = false;
  $("bags-list").replaceChildren(...bagList(found, model, picture));
  showShare();
  $("booklet-pdf").href = found.pdf;
  $("booklet-range").max = found.steps.length - 1;
  if (label !== null) turnTo(Math.max(0, found.steps.findIndex((s) => s.label === label)));
}

function turnTo(index) {
  if (!booklet.steps[index]) return;
  if (player.index === null) focusPieces(null);
  player.goTo(index);
}

// L'étape à l'écran a changé, ou la lecture a commencé ou fini.
function showPage() {
  const { step, index } = player;
  showMode();
  $("booklet-range").value = index;
  $("booklet-value").textContent = `${index + 1} sur ${booklet.steps.length}`;
  $("booklet-previous").disabled = index === 0;
  $("booklet-next").disabled = player.last;
  $("booklet-play").textContent = player.playing ? "Pause" : "Lecture";
  // Comme sur le papier : grand numéro, et panneau jaune pour un sous-ensemble.
  $("sheet").classList.toggle("apart", Boolean(step.letter));
  const numeral = document.createElement("strong");
  numeral.textContent = step.label;
  const place = [...stepNotes(booklet, index), step.page && `page ${step.page} du PDF`];
  $("booklet-label").replaceChildren(numeral, " ", sentence(place.filter(Boolean).join(", ")));
  $("booklet-parts").replaceChildren(...toTake(step).map(takeRow));
  $("booklet-doubt").hidden = !step.doubt;
}

function closeBooklet() {
  player.close();
  showMode();
  if (current) stage.setStep(Number($("step").value));
}

// Lien vers la notice pour l'iPhone ou l'iPad : ouvert et fermé ici, jamais tout seul.
async function showShare(action = loadShare) {
  const model = current;
  $("share-error").hidden = true;
  $("share-start").disabled = true;
  try {
    const share = await action(model);
    if (model !== current) return;
    const open = share.active && share.project === model.project && share.version === model.version;
    $("share-open").hidden = !open;
    $("share-start").hidden = open;
    if (open) {
      $("share-qr").src = `data:image/svg+xml,${encodeURIComponent(share.qr)}`;
      $("share-url").textContent = share.url;
      $("share-until").textContent = `Le lien marche jusqu'au ${format(share.expires_at)}.`;
    }
  } catch (error) {
    if (model !== current) return;
    $("share-error").textContent = sentence(error.message);
    $("share-error").hidden = false;
  } finally {
    $("share-start").disabled = false;
  }
}

function showMode() {
  const reading = player.index !== null;
  $("explode-field").hidden = reading || plate !== null || Boolean(current?.shape);
  $("step-field").hidden = reading || plate !== null || !current || current.steps < 2;
  $("motion-field").hidden = reading || plate !== null || !current?.motion;
  if (reading || plate !== null) restMotion();
  $("booklet-moves").hidden = $("booklet-close").hidden = $("sheet").hidden = !reading;
  $("plate-moves").hidden = plate === null;
  // Pendant le montage, toute la place va à l'étape.
  $("panel").hidden = reading || !current;
}

// Plateaux d'impression : une couleur chacun, validés un par un avec le code d'Alexandre.
async function showPlates(model, wanted) {
  tray = { plates: [] };
  plate = null;
  clearInterval(watching);
  $("plates").hidden = $("print-approval").hidden = $("shopping").hidden = $("prepare").hidden = true;
  $("bom-title").textContent = "Liste de pièces";
  if (model.project === undefined) return;
  let found;
  try {
    found = await loadPlates(model);
  } catch (error) {
    if (model !== current) return;
    $("plates").hidden = false;
    $("plates-open").hidden = true;
    $("plates-summary").textContent = `Plateaux illisibles : ${error.message}`;
    return;
  }
  if (model !== current) return;
  // Des pièces de calibration se préparent sur leur page, et une ancienne version ne se prépare pas.
  $("prepare").hidden =
    Boolean(model.shape) ||
    found.plates.length > 0 ||
    found.from_stock > 0 ||
    model.project.startsWith("calibration-") ||
    model.version !== Math.max(...model.versions);
  $("prepare-error").hidden = true;
  if (!found.plates.length) return;
  tray = found;
  $("plates").hidden = $("plates-open").hidden = false;
  const seconds = found.plates.reduce((sum, p) => sum + (p.seconds ?? 0), 0);
  const cut = found.plates.filter((p) => p.seconds !== null).length;
  const grams = found.plates.reduce((sum, p) => sum + p.grams, 0);
  $("plates-summary").textContent =
    `${plural(found.plates.length, "plateau", "plateaux")}, ` +
    `${number.format(Math.round(grams))} g d'ABS` +
    (cut === found.plates.length ? `, ${duration(seconds)} d'impression.` : `, ${cut} découpés.`) +
    ` Coût ${costText(found.cost)}.`;
  $("shopping-list").replaceChildren(...shoppingList(found.shopping));
  showNotes("plates-notes", [
    ...found.warnings,
    ...found.skipped.map((s) => `Non imprimable : ${s.count}× ${s.name}, ${s.color} (${s.reason})`),
  ]);
  $("plate").replaceChildren(
    ...found.plates.map((p) => new Option(`${p.number}, ${p.color}`, p.number)),
  );
  showPlateMode();
  if (wanted !== null) openPlate(wanted ?? 1);
}

async function openPlate(rank) {
  const model = current;
  const next = tray.plates.find((p) => p.number === Number(rank));
  if (!next) return;
  if (player.index !== null) closeBooklet();
  plate = next;
  $("code").value = $("code-again").value = "";
  showPlateMode();
  try {
    const shape = await loadPlate(model, next.number);
    if (model !== current || plate !== next) return;
    stage.showPlate(shape, next.color_value, tray.bed);
    next.shown = true;
    showMessage("");
  } catch (error) {
    if (model !== current || plate !== next) return;
    stage.closePlate();
    showMessage(`Plateau impossible à afficher : ${error.message}`);
  }
  showPrintApproval();
}

function closePlate() {
  plate = null;
  stage.closePlate();
  showMessage("");
  showPlateMode();
}

function showPlateMode() {
  const open = plate !== null;
  $("plates-open").classList.toggle("primary", !open);
  $("plates-open").textContent = open ? "Revenir au modèle" : "Voir les plateaux";
  $("plate-field").hidden = $("plate-detail").hidden = !open;
  $("print-approval").hidden = !open;
  const shape = Boolean(current.shape);
  $("approval").hidden = open || shape || current.project === undefined;
  $("shopping").hidden = open || !tray.shopping.lines.length;
  $("shape").hidden = open || !shape;
  $("booklet").hidden = open;
  $("selection").hidden = open || shape;
  $("remix").hidden = open || !$("remix").children.length;
  $("bom").parentElement.hidden = shape;
  if (!open) $("booklet").hidden = !booklet.steps.length;
  $("check").hidden = open || shape || current.project === undefined;
  $("bom-title").textContent = open ? "Pièces du plateau" : "Liste de pièces";
  $("bom").replaceChildren(
    ...(open
      ? plate.parts.map((p) => bomRow({ ...p, color: plate.color, color_value: plate.color_value }))
      : current.bom.map(bomRow)),
  );
  showMode();
  clearInterval(watching);
  $("printer").hidden = !open;
  if (!open) return;
  $("plate").value = plate.number;
  const rank = tray.plates.indexOf(plate);
  $("plate-value").textContent = `Plateau ${rank + 1} sur ${tray.plates.length}, ${plate.color}`;
  $("plate-previous").disabled = rank === 0;
  $("plate-next").disabled = rank === tray.plates.length - 1;
  showPlateFacts();
  $("plate-warnings").replaceChildren(
    ...[...plate.warnings, plate.error].filter(Boolean).map((text) => item(sentence(text))),
  );
  showPrintApproval();
  watchPrinter();
  watching = setInterval(() => isShown("modele") && !document.hidden && watchPrinter(), 3000);
}

function showPlateFacts() {
  const facts = [
    plural(plate.pieces, "pièce") + (plate.spares ? `, dont ${plate.spares} de rechange` : ""),
    `Couche de ${number.format(tray.layer_height)} mm`,
    tray.nozzle < 0.4 && `Buse de ${number.format(tray.nozzle)} mm à monter`,
    plate.supports ? "Avec supports" : "Sans supports",
    `${number.format(plate.grams)} g d'ABS`,
    plate.seconds === null ? "Durée inconnue : pas encore découpé" : `${duration(plate.seconds)} d'impression`,
  ].filter(Boolean);
  if (plate.done) facts.push(`Déjà imprimé ${plate.done} fois`);
  $("plate-facts").replaceChildren(...facts.map((text) => item(text)));
}

async function watchPrinter() {
  const shown = plate;
  let text;
  try {
    const p = await loadPrinter();
    const name = p.adapter === "simulated" ? "Imprimante simulée" : "Imprimante";
    const progress = percent.format(p.progress);
    text = {
      idle: `${name} : libre.`,
      preparing: `${name} : chauffe, buse à ${number.format(p.nozzle_temp_c)} °C.`,
      printing: `${name} : ${progress}, reste ${duration(p.remaining_s)}.`,
      paused: `${name} : en pause à ${progress}.`,
      finished: `${name} : terminé, plateau à vider.`,
      error: `${name} : ${p.errors.join(", ")}.`,
      offline: `${name} : injoignable.`,
    }[p.state];
    // Une validation utilisée ou une impression finie se voit sans recharger la page.
    if (p.state !== watchPrinter.last && shown) {
      watchPrinter.last = p.state;
      const fresh = await loadPlates(current);
      if (shown !== plate) return;
      for (const known of tray.plates) {
        const same = fresh.plates.find((f) => f.number === known.number);
        if (!same || same.sha256 !== known.sha256) continue;
        known.approval = same.approval;
        known.done = same.done;
      }
      showPlateFacts();
      showPrintApproval();
    }
  } catch {
    text = "État de l'imprimante inconnu.";
  }
  if (shown === plate) $("printer").textContent = text;
}

function showPrintApproval(error = "") {
  if (!plate) return;
  const { status, approved_at, expires_at } = plate.approval;
  const first = !tray.code_created_at;
  $("print-approval").dataset.status = status;
  $("print-status").textContent = {
    none: "Impression pas encore validée.",
    valid: `Impression validée le ${format(approved_at)}, une seule fois, jusqu'au ${format(expires_at)}.`,
    used: "Validation déjà utilisée. Valide encore pour réimprimer.",
    expired: `La validation a expiré le ${format(expires_at)}.`,
    revoked: "Validation retirée.",
    modified: "Le plateau a changé depuis la validation.",
    forged: "Attention : cette validation n'a pas été faite avec ton code. Elle est refusée.",
  }[status];
  // On ne valide que ce que l'écran montre, et qui a été découpé.
  const ready = plate.sha256 !== null && plate.shown === true;
  $("print-form").hidden = status === "valid" || !ready;
  $("code-intro").hidden = $("code-again-field").hidden = !first;
  $("code-again").required = first;
  $("code-label").textContent = first ? "Nouveau code" : "Ton code";
  $("print-approve").textContent = `Valider l'impression du plateau ${plate.number}`;
  $("print-revoke").hidden = status !== "valid";
  $("print-error").textContent = error;
  $("print-error").hidden = !error;
  $("print-note").textContent = first
    ? ""
    : `Code choisi le ${format(tray.code_created_at)}. Si cette date t'étonne, ne valide pas.`;
  if (tray.printer === "simulated") {
    $("print-note").textContent += " Imprimante simulée : rien ne sera réellement imprimé.";
  }
}

async function changePrint(action) {
  const [model, target] = [current, plate];
  const buttons = [$("print-approve"), $("print-revoke")];
  for (const button of buttons) button.disabled = true;
  let error = "";
  try {
    target.approval = await action(model, target);
  } catch (failure) {
    error = failure.message;
  }
  for (const button of buttons) button.disabled = false;
  $("code").value = $("code-again").value = "";
  if (target === plate) showPrintApproval(error);
}

// Contrôle du montage : demandé après l'affichage, car il peut prendre quelques secondes.
async function showCheck(model, highlight) {
  $("check").hidden = model.project === undefined;
  if (model.project === undefined) return;
  focusPieces(null);
  $("check").dataset.status = "pending";
  $("check-status").textContent = "Contrôle en cours…";
  $("check-problems").replaceChildren();
  let check;
  try {
    check = await loadCheck(model);
  } catch (error) {
    if (model === current) $("check-status").textContent = `Contrôle impossible : ${error.message}`;
    return;
  }
  if (model !== current) return;
  $("check").dataset.status = check.status;
  const load = check.load === null ? "" : ` Tenon le plus chargé : ${percent.format(check.load)}.`;
  $("check-status").textContent = {
    ok: `Tout s'emboîte et tient debout.${load}`,
    warning: `Des points sont à vérifier.${load}`,
    error: "Ne peut pas se monter ou tenir tel quel.",
    loose: "Pièces posées à plat : rien à contrôler.",
  }[check.status];
  $("check-problems").replaceChildren(...check.problems.slice(0, 30).map(problemRow));
  if (check.problems.length > 30) {
    $("check-problems").append(item(`… et ${number.format(check.problems.length - 30)} autres`));
  }
  if (highlight) {
    const serious = check.problems.filter((p) => p.level !== "info");
    focusPieces(serious.flatMap((p) => p.pieces));
  }
}

function problemRow(problem) {
  const label = problem.text[0].toUpperCase() + problem.text.slice(1);
  if (!problem.pieces.length) {
    const row = item(label);
    row.dataset.level = problem.level;
    return row;
  }
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = label;
  button.title = "Montrer ces pièces";
  button.addEventListener("click", () => focusPieces(problem.pieces));
  const row = item(button);
  row.dataset.level = problem.level;
  return row;
}

function focusPieces(numbers) {
  const some = Boolean(numbers?.length);
  if (some && plate !== null) closePlate();
  if (some && player.index !== null) closeBooklet(); // ces pièces peuvent être posées plus tard
  stage.focus(some ? new Set(numbers.map((n) => n - 1)) : null);
  $("show-all").hidden = !some;
}

// Set importé : ses pièces sont-elles celles de la boîte ?
function showInventory(check) {
  $("inventory").hidden = !check;
  if (!check) return;
  $("inventory").dataset.status = check.status;
  const found = number.format(check.matched);
  const loose = check.layout === "parts";
  $("inventory-status").textContent =
    `${found} pièces sur ${number.format(check.official)} de l'inventaire officiel ` +
    (loose ? "sont posées ici, une couleur par étape." : "sont dans le modèle.");
  $("inventory-loose").hidden = !loose;
  $("instructions").href =
    `https://www.lego.com/service/building-instructions/${check.set_number.split("-")[0]}`;
  const piece = (label, row) =>
    item(`${label} : ${row.count}× ${row.name}, ${row.color} (${row.part})`);
  $("inventory-problems").replaceChildren(
    ...check.missing.map((row) => piece("Manque", row)),
    ...check.extra.map((row) => piece("En trop", row)),
    ...check.colors.map((row) => item(`Couleur : ${row.count}× ${row.official}, ici ${row.model}`)),
  );
  const details = $("inventory-details");
  details.hidden = !check.equivalents.length;
  details.querySelector("summary").textContent = plural(check.equivalents.length, "équivalence");
  details.querySelector("ul").replaceChildren(
    ...check.equivalents.map((row) =>
      item(`${row.count}× ${row.official} = ${row.model} (${row.reason})`),
    ),
  );
}

function item(...content) {
  const li = document.createElement("li");
  li.append(...content);
  return li;
}

function bomRow(row) {
  const swatch = document.createElement("span");
  swatch.className = "swatch";
  swatch.style.backgroundColor = row.color_value;
  const name = document.createElement("span");
  name.textContent = `${row.name}, ${row.color}`;
  const count = document.createElement("strong");
  count.textContent = `${row.count}×`;
  return item(count, swatch, name);
}

// Pièce à prendre pour l'étape : sa vignette aide plus que sa couleur.
function takeRow(row) {
  const line = bomRow(row);
  const image = document.createElement("img");
  image.src = picture(row);
  image.alt = "";
  line.querySelector(".swatch").replaceWith(image);
  return line;
}

function showStep() {
  const { value, max } = $("step");
  $("step-value").textContent = `${value} sur ${max}`;
}

function showSelection(brick) {
  const coordinate = (value) => number.format(value);
  $("selected").textContent = brick
    ? `N° ${current.bricks.indexOf(brick) + 1} : ${brick.name}, ${brick.color_name} (${brick.ldraw_id}). ` +
      `Position ${coordinate(brick.x)} ; ${coordinate(brick.y)}, ` +
      `hauteur ${plural(brick.z, "plaque")}, étape ${brick.step}.`
    : "Clique sur une pièce du modèle.";
}

function showApproval(error = "") {
  const { status, approved_at, expires_at } = current.approval;
  const texts = {
    none: "Pas encore validé.",
    valid: `Validé le ${format(approved_at)}, jusqu'au ${format(expires_at)}.`,
    expired: `La validation a expiré le ${format(expires_at)}.`,
    revoked: "Validation retirée.",
    modified: "Les fichiers ont changé depuis l'affichage. Demande une nouvelle version à Claude.",
  };
  $("approval").dataset.status = status;
  $("approval-status").textContent = texts[status];
  $("approve").textContent = `Valider la version ${current.version}`;
  $("approve").hidden = status === "valid" || status === "modified";
  $("revoke").hidden = status !== "valid";
  $("approval-error").textContent = error;
  $("approval-error").hidden = !error;

  // L'expiration se voit même si la page reste ouverte.
  clearTimeout(expiry);
  if (status === "valid") {
    expiry = setTimeout(
      () => {
        current.approval.status = "expired";
        showApproval();
      },
      Math.max(0, new Date(expires_at) - Date.now()),
    );
  }
}

async function change(action) {
  const model = current;
  const buttons = [$("approve"), $("revoke")];
  for (const button of buttons) button.disabled = true;
  let error = "";
  try {
    model.approval = await action(model);
  } catch (failure) {
    error = failure.message;
  }
  for (const button of buttons) button.disabled = false;
  if (model === current) showApproval(error);
}

$("version").addEventListener("change", ({ target }) =>
  display({ kind: "project", project: current.project, version: Number(target.value) }),
);
$("explode").addEventListener("input", ({ target }) => {
  restMotion();
  stage.setExplosion(Number(target.value));
});
$("step").addEventListener("input", ({ target }) => {
  showStep();
  stage.setStep(Number(target.value));
});
$("booklet-open").addEventListener("click", () => turnTo(0));
$("booklet-close").addEventListener("click", closeBooklet);
$("booklet-previous").addEventListener("click", () => player.previous());
$("booklet-next").addEventListener("click", () => player.next());
$("booklet-play").addEventListener("click", () => player.toggle());
$("booklet-replay").addEventListener("click", () => player.replay());
$("share-start").addEventListener("click", () => showShare(startShare));
$("share-stop").addEventListener("click", () => showShare(stopShare));
$("booklet-range").addEventListener("input", ({ target }) => turnTo(Number(target.value)));
document.addEventListener("keydown", (event) => {
  if (!isShown("modele") || (player.index === null && plate === null)) return;
  if (event.target.closest("input, select, dialog")) return;
  if (event.key === "Escape") return player.index === null ? closePlate() : closeBooklet();
  const move = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
  if (!move) return;
  if (player.index === null) movePlate(move);
  else if (move > 0) player.next();
  else player.previous();
});
$("plates-open").addEventListener("click", () => (plate === null ? openPlate(1) : closePlate()));
const movePlate = (move) => openPlate(tray.plates[tray.plates.indexOf(plate) + move]?.number);
$("plate-previous").addEventListener("click", () => movePlate(-1));
$("plate-next").addEventListener("click", () => movePlate(1));
$("plate").addEventListener("change", ({ target }) => openPlate(target.value));
$("prepare-start").addEventListener("click", async ({ target }) => {
  const { project } = current;
  target.disabled = true;
  try {
    // Un parcours déjà ouvert pour ce projet se reprend, il ne se double pas.
    const known = (await loadLibrary()).find((p) => p.id === project)?.journey;
    go("parcours", known ?? (await createJourney({ source: "project", title: project })).id);
  } catch (error) {
    $("prepare-error").textContent = error.message;
    $("prepare-error").hidden = false;
  }
  target.disabled = false;
});
$("print-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const [code, again] = [$("code").value, $("code-again").value];
  if (!tray.code_created_at && code !== again) {
    showPrintApproval("Les deux codes sont différents.");
    return;
  }
  changePrint(async (model, target) => {
    if (!tray.code_created_at) {
      tray.code_created_at = (await createCode(code)).code_created_at;
    }
    return approvePlate(model, target, code);
  });
});
$("print-revoke").addEventListener("click", () => changePrint(revokePlate));
$("show-all").addEventListener("click", () => focusPieces(null));
$("recenter").addEventListener("click", () => stage.recenter());
$("approve").addEventListener("click", () => change(approve));
$("revoke").addEventListener("click", () => change(revoke));

// Projet supprimé : ne plus le montrer, ni ici ni à la prochaine visite.
window.addEventListener(GONE, ({ detail }) => {
  if (pending?.project === detail) pending = null;
  if (current?.project !== detail) return;
  request++;
  clearInterval(watching);
  player?.load([]);
  current = plate = null;
  stage?.clear();
  stage?.render();
  $("panel").hidden = $("controls").hidden = $("sheet").hidden = true;
});

// Sans demande précise : la dernière vue de Claude, sinon le projet le plus récent.
async function showLatest() {
  const mine = request;
  const [view, projects] = await Promise.all([loadView(), loadLibrary()]).catch(() => [null, []]);
  if (mine !== request || current) return;
  pending = null;
  const last = projects.find((p) => p.version > 0 && !p.calibration);
  if (view && view.kind !== "empty") display(view);
  else if (last) display({ kind: "project", project: last.id, version: last.version, mode: "model" });
  else $("message").innerHTML = 'Pas encore de modèle. <a href="#accueil">Commencer un projet</a>';
}

// Vue choisie par Claude : gardée jusqu'à ce que la page soit à l'écran.
export function receive(view) {
  if (view.kind !== "empty") pending = view;
}

export default {
  id: "modele",
  label: "Modèle",
  mount() {
    stage = createStage();
  },
  // « projet/version/mode/numéro » (les deux derniers facultatifs), ou rien : la vue de Claude,
  // sinon le modèle déjà à l'écran.
  show(argument) {
    stage?.resize();
    if (argument) {
      const [project, version, mode = "model", rank] = argument.split("/");
      display({ kind: "project", project, version: Number(version), mode, plate: Number(rank) || 1 });
    } else if (pending) {
      display(pending);
      pending = null;
    } else if (!current) {
      showLatest();
    }
  },
};
