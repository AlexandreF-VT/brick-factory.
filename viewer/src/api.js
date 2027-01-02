// Échanges avec le moteur (API locale, même origine).

export async function request(url, options) {
  const response = await fetch(url, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = typeof data.detail === "string" ? data.detail : `erreur ${response.status}`;
    throw new Error(detail);
  }
  return data;
}

export const loadView = () => request("/api/view");
export const listProjects = () => request("/api/projects");

export function loadModel(view) {
  if (view.kind === "part") {
    const color = encodeURIComponent(view.color);
    return request(`/api/parts/${encodeURIComponent(view.part)}?color=${color}`);
  }
  return request(`/api/projects/${encodeURIComponent(view.project)}/versions/${view.version}`);
}

export const loadShape = (model) =>
  request(`/api/projects/${encodeURIComponent(model.project)}/versions/${model.version}/shape`);

export const loadCheck = (model) =>
  request(`/api/projects/${encodeURIComponent(model.project)}/versions/${model.version}/check`);

export const loadInstructions = (model) =>
  request(
    `/api/projects/${encodeURIComponent(model.project)}/versions/${model.version}/instructions`,
  );

// Notice suivie sur l'iPhone ou l'iPad.
export const loadShare = () => request("/api/share");
export const startShare = (model) =>
  send(
    `/api/projects/${encodeURIComponent(model.project)}/versions/${model.version}/share`,
    "POST",
  );
export const stopShare = () => send("/api/share", "DELETE");

function changeApproval(model, method, body) {
  const project = encodeURIComponent(model.project);
  return request(`/api/projects/${project}/versions/${model.version}/approval`, {
    method,
    headers: { "Content-Type": "application/json", "X-Brick-Factory": "viewer" },
    body: body && JSON.stringify(body),
  });
}

// L'empreinte envoyée est celle du modèle affiché : si les fichiers ont changé, refus.
export const approve = (model) => changeApproval(model, "POST", { digest: model.digest });
export const revoke = (model) => changeApproval(model, "DELETE");

// Plateaux d'impression. Le code part vers le moteur local, et n'est gardé nulle part.
const plateUrl = (model, plate) =>
  `/api/projects/${encodeURIComponent(model.project)}/versions/${model.version}/plates` +
  (plate ? `/${plate}` : "");

export const send = (url, method, body) =>
  request(url, {
    method,
    headers: { "Content-Type": "application/json", "X-Brick-Factory": "viewer" },
    body: body && JSON.stringify(body),
  });

export const loadPlates = (model) => request(plateUrl(model));
export const loadPlate = (model, plate) => request(plateUrl(model, plate));
export const loadPrinter = () => request("/api/printer");
export const createCode = (code) => send("/api/approval-code", "POST", { code });
export const approvePlate = (model, plate, code) =>
  send(`${plateUrl(model, plate.number)}/approval`, "POST", { sha256: plate.sha256, code });
export const revokePlate = (model, plate) =>
  send(`${plateUrl(model, plate.number)}/approval`, "DELETE");

// Suit la vue choisie par Claude. EventSource se reconnecte tout seul.
export function followView(onView, onConnection) {
  const source = new EventSource("/api/events");
  source.onopen = () => onConnection(true);
  source.onerror = () => onConnection(false);
  source.onmessage = (event) => onView(JSON.parse(event.data));
}

// Usage guidé : parcours, bibliothèque, dépannage.
export const listJourneys = () => request("/api/journeys");
export const loadJourney = (id) => request(`/api/journeys/${encodeURIComponent(id)}`);
export const answerJourney = (id, action, options) =>
  send(`/api/journeys/${encodeURIComponent(id)}`, "POST", { action, ...options });
export const forgetJourney = (id) => send(`/api/journeys/${encodeURIComponent(id)}`, "DELETE");

export function createJourney({ files = [], ...fields }) {
  const body = new FormData();
  for (const [name, value] of Object.entries(fields)) if (value != null) body.append(name, value);
  for (const file of files) body.append("files", file);
  return request("/api/journeys", {
    method: "POST",
    headers: { "X-Brick-Factory": "viewer" },
    body,
  });
}

export const searchSets = (query) => request(`/api/sets?q=${encodeURIComponent(query)}`);
export const loadLibrary = () => request("/api/library");
export const markBuilt = (project, built) =>
  send(`/api/projects/${encodeURIComponent(project)}/built`, "POST", { built });
export const discardProject = (project) =>
  send(`/api/projects/${encodeURIComponent(project)}`, "DELETE");
export const loadTrash = () => request("/api/trash");
export const restoreProject = (project) =>
  send(`/api/trash/${encodeURIComponent(project)}/restore`, "POST");
export const eraseProject = (project) => send(`/api/trash/${encodeURIComponent(project)}`, "DELETE");
export const emptyTrash = () => send("/api/trash", "DELETE");
export const pictureUrl = (project, version) =>
  `/api/projects/${encodeURIComponent(project)}/versions/${version}/picture.png`;
export const loadHelp = () => request("/api/help");
export const startRepair = (name) => send(`/api/help/${name}`, "POST");

// Création : refaire un modèle autrement, mosaïque, minifig.
const projectUrl = (project) => `/api/projects/${encodeURIComponent(project)}`;
export const loadRemix = (model, apart) =>
  request(`${projectUrl(model.project)}/versions/${model.version}/remix?take_apart=${apart}`);
export const loadVariants = (project) => request(`${projectUrl(project)}/variants`);
export const loadRemixJob = (project) => request(`${projectUrl(project)}/remix`);
export const startRemix = (project, wish) => send(`${projectUrl(project)}/remix`, "POST", wish);
export const forgetRemix = (project) => send(`${projectUrl(project)}/remix`, "DELETE");
export const recolor = (model, body) =>
  send(`${projectUrl(model.project)}/versions/${model.version}/recolor`, "POST", body);
export const keepVersion = (project, version) =>
  send(`${projectUrl(project)}/versions/${version}/keep`, "POST");

function sendPhoto(url, photo, options, title) {
  const body = new FormData();
  body.append("photo", photo, "photo");
  body.append("options", JSON.stringify(options));
  if (title) body.append("title", title);
  return request(url, { method: "POST", headers: { "X-Brick-Factory": "viewer" }, body });
}
export const previewMosaic = (photo, options) => sendPhoto("/api/mosaics/preview", photo, options);
export const createMosaic = (photo, options, title) => sendPhoto("/api/mosaics", photo, options, title);
export const loadMinifigChoices = () => request("/api/minifigs/choices");
export const previewMinifig = (minifig) => send("/api/minifigs/preview", "POST", minifig);
export const createMinifig = (title, minifig) => send("/api/minifigs", "POST", { title, minifig });

// Tous les sets LEGO : photos et notices.
const setUrl = (number) => `/api/catalog/${encodeURIComponent(number)}`;
export const browseSets = (filters) => request(`/api/catalog?${new URLSearchParams(filters)}`);
export const loadCatalog = () => request("/api/catalog-overview");
export const loadSet = (number) => request(setUrl(number));
export const setPicture = (number, size) => `${setUrl(number)}/picture?size=${size}`;
export const searchNotice = (number) => send(`${setUrl(number)}/search`, "POST");
export const downloadNotice = (number) => send(`${setUrl(number)}/download`, "POST");
export const pauseSearch = (paused) => send("/api/catalog-search", "POST", { paused });

// Ranger et partager : étiquettes, vitrine, exports, statistiques.
export const saveTags = (project, tags) => send(`${projectUrl(project)}/tags`, "PUT", { tags });
export const loadShowcase = (project) => request(`${projectUrl(project)}/showcase`);
export const saveStory = (project, text) => send(`${projectUrl(project)}/story`, "PUT", { text });
export const loadExports = (project, version) => request(`${projectUrl(project)}/versions/${version}/exports`);
export const loadStatistics = () => request("/api/statistics");

// Sets géants : taille, solidité, sections.
const giantUrl = (id) => `/api/giants/${encodeURIComponent(id)}`;
export const listGiants = () => request("/api/giants");
export const loadGiantChoices = () => request("/api/giants-choices");
export const createGiant = (wish) => send("/api/giants", "POST", wish);
export const loadGiant = (id) => request(giantUrl(id));
export const loadGiantView = (id) => request(`${giantUrl(id)}/view`);
export const forgetGiant = (id) => send(giantUrl(id), "DELETE");
export const makeSection = (id, number) => send(`${giantUrl(id)}/sections/${number}`, "POST");
export const giantPlan = (id) => `${giantUrl(id)}/plan.csv`;
