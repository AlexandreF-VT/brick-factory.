// Échanges avec le moteur (API locale, même origine).

async function request(url, options) {
  const response = await fetch(url, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = typeof data.detail === "string" ? data.detail : `erreur ${response.status}`;
    throw new Error(detail);
  }
  return data;
}

export const listProjects = () => request("/api/projects");

export function loadModel(view) {
  if (view.kind === "part") {
    const color = encodeURIComponent(view.color);
    return request(`/api/parts/${encodeURIComponent(view.part)}?color=${color}`);
  }
  return request(`/api/projects/${encodeURIComponent(view.project)}/versions/${view.version}`);
}

export const loadCheck = (model) =>
  request(`/api/projects/${encodeURIComponent(model.project)}/versions/${model.version}/check`);

export const loadInstructions = (model) =>
  request(
    `/api/projects/${encodeURIComponent(model.project)}/versions/${model.version}/instructions`,
  );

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

const send = (url, method, body) =>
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
