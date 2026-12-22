import "./style.css";
import { approve, followView, listProjects, loadCheck, loadInstructions, loadModel, revoke } from "./api.js";
import { Stage } from "./stage.js";

const $ = (id) => document.getElementById(id);
const number = new Intl.NumberFormat("fr-FR");
const percent = new Intl.NumberFormat("fr-FR", { style: "percent" });
const moment = new Intl.DateTimeFormat("fr-FR", { dateStyle: "long", timeStyle: "short" });

let current = null; // modèle affiché, tel que renvoyé par l'API
let request = 0; // seule la dernière demande d'affichage compte
let expiry = 0;
let booklet = { steps: [] }; // notice de la version affichée
let page = null; // étape de la notice à l'écran, ou null hors de la notice

const stage = createStage();

function createStage() {
  try {
    return new Stage($("scene"), showSelection);
  } catch {
    showMessage("La 3D (WebGL) n'est pas disponible dans ce navigateur. Essaie Chrome ou Safari.");
    return null;
  }
}

function showMessage(text) {
  $("message").textContent = text;
  $("message").hidden = !text;
}

function plural(count, word) {
  return `${number.format(count)} ${word}${count > 1 ? "s" : ""}`;
}

async function display(view) {
  if (view.kind === "empty" || !stage) return;
  const mine = ++request;
  showMessage("Chargement…");
  try {
    const model = await loadModel(view);
    const scene = await stage.load(model.ldraw, model.bricks);
    if (mine !== request) return;
    current = model;
    stage.explosion = view.mode === "exploded" ? 1 : 0;
    stage.show(scene, model.inventory?.layout === "parts");
    showMessage("");
    showPanel(model);
    showCheck(model, view.mode === "defects");
    showBooklet(model, view.mode === "instructions" ? (view.step ?? "") : null);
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
  $("explode").value = stage.explosion;

  const step = $("step");
  step.max = model.steps;
  step.value = model.steps;
  showStep();

  $("warnings").replaceChildren(...model.warnings.map((text) => item(text)));
  $("bom").replaceChildren(...model.bom.map(bomRow));

  const isProject = model.project !== undefined;
  $("version-field").hidden = $("approval").hidden = !isProject;
  if (isProject) {
    const options = [...model.versions].reverse().map((v) => new Option(v, v));
    $("version").replaceChildren(...options);
    $("version").value = model.version;
    showApproval();
  }
  showInventory(model.inventory);
  refreshProjects();
}

// Notice : les mêmes étapes que le PDF, à feuilleter en 3D.
async function showBooklet(model, label) {
  booklet = { steps: [] };
  closeBooklet();
  $("booklet").hidden = true;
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
  $("booklet").hidden = false;
  $("booklet-open").parentElement.hidden = false;
  $("booklet-summary").textContent =
    `${plural(found.steps.length, "étape")} sur ${plural(found.pages, "page")}.`;
  $("booklet-pdf").href = found.pdf;
  $("booklet-range").max = found.steps.length - 1;
  if (label !== null) turnTo(Math.max(0, found.steps.findIndex((s) => s.label === label)));
}

function turnTo(index) {
  if (index < 0 || index >= booklet.steps.length) return;
  const step = booklet.steps[index];
  const entering = page === null;
  page = index;
  showMode();
  if (entering) focusPieces(null);
  stage.showBooklet(step);
  $("booklet-range").value = index;
  $("booklet-value").textContent = `${step.label} (${index + 1} sur ${booklet.steps.length})`;
  $("booklet-previous").disabled = index === 0;
  $("booklet-next").disabled = index === booklet.steps.length - 1;
  const place = step.letter
    ? `Sous-ensemble ${step.letter}${step.count > 1 ? `, à monter ${step.count} fois` : ""}. `
    : "";
  $("booklet-label").textContent =
    `${place}Étape ${step.label}` + (step.page ? `, page ${step.page}` : "");
  const rows = step.parts.map(bomRow);
  if (step.subassembly) {
    const { letter, count } = step.subassembly;
    rows.push(item(`Poser le sous-ensemble ${letter}${count > 1 ? ` (${count} fois)` : ""}`));
    rows.at(-1).className = "whole";
  }
  $("booklet-parts").replaceChildren(...rows);
  $("booklet-doubt").hidden = !step.doubt;
}

function closeBooklet() {
  if (page !== null) stage.closeBooklet();
  page = null;
  showMode();
  if (current) stage.setStep(Number($("step").value));
}

function showMode() {
  const reading = page !== null;
  $("explode-field").hidden = reading;
  $("step-field").hidden = reading || !current || current.steps < 2;
  $("booklet-moves").hidden = $("booklet-step").hidden = !reading;
  $("booklet-open").textContent = reading ? "Fermer la notice" : "Feuilleter en 3D";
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
  if (some && page !== null) closeBooklet(); // ces pièces peuvent être posées plus tard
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

function format(date) {
  return date ? moment.format(new Date(date)) : "";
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

async function refreshProjects() {
  const select = $("project");
  try {
    const projects = (await listProjects()).filter((p) => p.latest > 0);
    select.replaceChildren(
      new Option(projects.length ? "Choisir…" : "Aucun projet", ""),
      ...projects.map((p) => new Option(p.name, p.id)),
    );
    select.latest = Object.fromEntries(projects.map((p) => [p.id, p.latest]));
    select.disabled = !projects.length;
    select.value = current?.project ?? "";
  } catch {
    select.disabled = true;
  }
}

$("project").addEventListener("change", ({ target }) => {
  if (!target.value) return;
  display({ kind: "project", project: target.value, version: target.latest[target.value] });
});
$("version").addEventListener("change", ({ target }) =>
  display({ kind: "project", project: current.project, version: Number(target.value) }),
);
$("explode").addEventListener("input", ({ target }) => stage.setExplosion(Number(target.value)));
$("step").addEventListener("input", ({ target }) => {
  showStep();
  stage.setStep(Number(target.value));
});
$("booklet-open").addEventListener("click", () => (page === null ? turnTo(0) : closeBooklet()));
$("booklet-previous").addEventListener("click", () => turnTo(page - 1));
$("booklet-next").addEventListener("click", () => turnTo(page + 1));
$("booklet-range").addEventListener("input", ({ target }) => turnTo(Number(target.value)));
document.addEventListener("keydown", (event) => {
  if (page === null || event.target.closest("input, select")) return;
  const move = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
  if (move) turnTo(page + move);
});
$("show-all").addEventListener("click", () => focusPieces(null));
$("recenter").addEventListener("click", () => stage.recenter());
$("approve").addEventListener("click", () => change(approve));
$("revoke").addEventListener("click", () => change(revoke));

let shownRev = null;
followView(
  (view) => {
    // Après une reconnexion, la même vue est renvoyée : garder l'écran tel quel.
    if (view.rev === shownRev) return;
    shownRev = view.rev;
    display(view);
  },
  (connected) => {
    $("status").textContent = connected
      ? "Connecté"
      : "Moteur arrêté. Demande à Claude de rouvrir la visionneuse.";
    $("status").dataset.connected = connected;
    if (connected) refreshProjects();
  },
);
