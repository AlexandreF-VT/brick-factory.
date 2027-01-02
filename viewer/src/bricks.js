// Petites scènes en briques, dessinées en perspective isométrique (SVG).
const NS = "http://www.w3.org/2000/svg";
const [ACROSS, DOWN, UP] = [13, 7.5, 5.6]; // un tenon vers la droite, vers le bas ; une plaque

const at = (x, y, z) => [(x - y) * ACROSS, (x + y) * DOWN - z * UP];
const path = (points) => `M${points.map((p) => p.map((v) => v.toFixed(1)).join(" ")).join("L")}Z`;

function shade(color, amount) {
  const channels = color.match(/\w\w/g).map((c) => parseInt(c, 16));
  const target = amount > 0 ? 255 : 0;
  const mixed = channels.map((c) => Math.round(c + (target - c) * Math.abs(amount)));
  return `rgb(${mixed.join(",")})`;
}

function draw(group, tag, attributes) {
  const node = document.createElementNS(NS, tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  group.append(node);
}

// [x, y, z, largeur, profondeur, hauteur en plaques, couleur, tenons]
function brick(group, [x, y, z, w, d, h, color, studs = true]) {
  const [X, Y, Z] = [x + w, y + d, z + h];
  const line = { stroke: shade(color, -0.55), "stroke-width": 0.8, "stroke-linejoin": "round" };
  const face = (points, light) =>
    draw(group, "path", { d: path(points.map((p) => at(...p))), fill: shade(color, light), ...line });
  face([[x, Y, z], [X, Y, z], [X, Y, Z], [x, Y, Z]], -0.12);
  face([[X, y, z], [X, Y, z], [X, Y, Z], [X, y, Z]], -0.3);
  face([[x, y, Z], [X, y, Z], [X, Y, Z], [x, Y, Z]], 0.12);
  if (!studs) return;
  for (let i = 0; i < w; i++) {
    for (let j = 0; j < d; j++) {
      const [cx, cy] = at(x + i + 0.5, y + j + 0.5, Z);
      const [rx, ry, up] = [5.4, 3.1, 3];
      const side = `M${cx - rx} ${cy}v${-up}h${2 * rx}v${up}A${rx} ${ry} 0 0 1 ${cx - rx} ${cy}Z`;
      draw(group, "path", { d: side, fill: shade(color, -0.12), ...line });
      draw(group, "ellipse", { cx, cy: cy - up, rx, ry, fill: shade(color, 0.12), ...line });
    }
  }
}

const [RED, WHITE, BLUE, YELLOW] = ["#c91a09", "#f4f4f4", "#0055bf", "#f2cd37"];
const [GREEN, BROWN, GREY, DARK] = ["#237841", "#7a4a28", "#a0a5a9", "#3b4247"];

// De l'arrière vers l'avant, et de bas en haut.
const SCENES = {
  set: [
    [0, 0, 0, 5, 5, 1, GREEN],
    [1, 1, 1, 3, 3, 3, WHITE, false],
    [1, 1, 4, 3, 3, 3, RED, false],
    [1, 1, 7, 3, 3, 1, DARK],
    [1, 1, 8, 1, 1, 3, RED],
  ],
  photo: [
    [0, 0, 0, 5, 2, 9, DARK, false],
    [0, 0, 9, 5, 2, 1, GREY, false],
    [3, 0, 10, 1, 1, 1, RED],
  ],
  idea: [
    [1, 1, 0, 1, 1, 6, BROWN, false],
    [0, 0, 6, 3, 3, 3, GREEN],
    [0, 0, 9, 2, 2, 3, "#58ab41"],
    [0, 0, 12, 1, 1, 2, YELLOW],
  ],
  file: [
    [0, 0, 0, 5, 5, 2, BLUE, false],
    [0.75, 0.75, 2, 3.5, 3.5, 2, BLUE, false],
    [1.5, 1.5, 4, 2, 2, 3, "#5a93db"],
  ],
  // Une plaque et un cœur en plots.
  mosaic: [
    [0, 0, 0, 5, 5, 1, DARK, false],
    ...[0, 1, 2, 3, 4].flatMap((x) =>
      [0, 1, 2, 3, 4].map((y) => {
        const heart = [".X.X.", "XXXXX", "XXXXX", ".XXX.", "..X.."][y][x] === "X";
        return [x, y, 1, 1, 1, 0.6, heart ? RED : WHITE];
      }),
    ),
  ],
  minifig: [
    [0, 0, 0, 4, 3, 1, GREEN],
    [1, 1, 1, 0.95, 1, 3.6, BLUE, false],
    [2.05, 1, 1, 0.95, 1, 3.6, BLUE, false],
    [1, 1, 4.6, 2, 1, 0.8, DARK, false],
    [0.55, 1, 6.2, 0.45, 1, 3.2, RED, false],
    [1, 1, 5.4, 2, 1, 4.4, RED, false],
    [3, 1, 6.2, 0.45, 1, 3.2, RED, false],
    [1.4, 1, 9.8, 1.2, 1, 2.8, YELLOW, false],
    [1.3, 0.9, 12.6, 1.4, 1.2, 1.2, BROWN, false],
  ],
  // Un grand arbre, et une brique à son pied pour l'échelle.
  giant: [
    [1, 1, 0, 1, 1, 6, BROWN, false],
    [0, 0, 6, 3, 3, 3, GREEN],
    [-0.5, -0.5, 9, 4, 4, 3, GREEN],
    [0, 0, 12, 3, 3, 2, "#58ab41"],
  ],
  // Une ligne par étape de la visite guidée.
  visit: [
    [0, 0, 0, 5, 5, 1, GREEN],
    [1, 1, 1, 3, 3, 2, WHITE],
    [1, 1, 3, 3, 3, 2, BLUE],
    [1, 1, 5, 3, 3, 1, YELLOW],
    [1, 1, 6, 3, 3, 2, RED],
    [1, 1, 8, 2, 2, 1, RED],
    [1, 1, 9, 1, 1, 1, DARK],
    [1, 1, 10, 1, 1, 1, WHITE],
    [1, 1, 11, 1, 1, 1, DARK],
  ],
};

// Les `steps` premières briques d'une scène, dans le cadre de la scène entière.
export function build(name, steps) {
  const svg = document.createElementNS(NS, "svg");
  const group = document.createElementNS(NS, "g");
  for (const one of SCENES[name].slice(0, steps)) brick(group, one);
  if (name === "photo") {
    // Objectif rond, plaqué sur la face avant de l'appareil.
    const [cx, cy] = at(2.5, 2, 4.4);
    const lens = (r, fill) =>
      draw(group, "circle", {
        r, fill, transform: `matrix(1 ${DOWN / ACROSS} 0 1 ${cx} ${cy})`, stroke: "#15191c",
      });
    lens(17, GREY);
    lens(12, "#1b2a36");
    lens(5, "#6fa8dc");
  }
  svg.append(group);
  // Toutes les scènes sont posées sur la même ligne, au milieu du cadre.
  const corners = SCENES[name].flatMap(([x, y, z, w, d, h]) => [
    at(x + w, y, z), at(x, y + d, z), at(x + w, y + d, z), at(x, y, z + h),
  ]);
  const [left, right] = [Math.min, Math.max].map((pick) => pick(...corners.map(([px]) => px)));
  const ground = Math.max(...corners.map(([, py]) => py));
  svg.setAttribute("viewBox", `${(left + right) / 2 - 70} ${ground - 122} 140 124`);
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", "scene");
  return svg;
}

export const scene = (name) => build(name);
