// Scène 3D : chargement LDraw, sélection, vue éclatée, étapes.
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { LDrawLoader } from "three/addons/loaders/LDrawLoader.js";
import { toCreasedNormals } from "three/addons/utils/BufferGeometryUtils.js";
import { Batches, OutlineMaterial } from "./batches.js";
import { isDark, THEME } from "./display.js";

const SMOOTH_ANGLE = Math.PI / 6;
const LDU = 0.4; // mm
const STUD = 8; // mm
const VIEW_MS = 450; // la vue se tourne, puis les pièces arrivent
const MOVE_MS = 700;
const CLICK_TOLERANCE = 5; // px : au-delà, c'est une rotation de la vue

const easeOut = (t) => 1 - (1 - t) ** 3;
const share = (time, length) => Math.min(1, Math.max(0, time / length));

const bytes = (text) => Uint8Array.from(atob(text), (c) => c.charCodeAt(0)).buffer;
const bedColor = () => (isDark() ? 0x3d5061 : 0xb7c8d5);

// LDrawLoader demande toutes les pièces à la fois : il préparerait chaque exemplaire d'une même
// pièce avant de garder le premier. Ici, les suivants attendent celui-ci et le recopient.
function prepareOnce(cache) {
  const load = cache.loadModel.bind(cache);
  const first = new Map();
  cache.loadModel = async (name) => {
    const key = name.toLowerCase();
    if (!first.has(key)) {
      first.set(key, load(name));
      return first.get(key);
    }
    await first.get(key).catch(() => {});
    return load(name);
  };
}

const corners = ({ min, max }) =>
  [min.x, max.x].flatMap((x) =>
    [min.y, max.y].flatMap((y) => [min.z, max.z].map((z) => new THREE.Vector3(x, y, z))),
  );

export class Stage {
  constructor(container, onSelect) {
    this.container = container;
    this.onSelect = onSelect;
    this.pieces = [];
    this.selected = null;
    this.explosion = 0;
    this.margin = 1.4; // autour d'une étape : les commandes de l'app sont posées sur la scène

    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    container.prepend(this.renderer.domElement);

    this.scene = new THREE.Scene();
    this.scene.add(new THREE.HemisphereLight(0xffffff, 0x8d8d8d, 2.4));
    const sun = new THREE.DirectionalLight(0xffffff, 2.2);
    sun.position.set(-60, 120, 90);
    this.scene.add(sun);

    this.camera = new THREE.PerspectiveCamera(35, 1, 0.5, 20000);
    this.camera.position.set(-60, 60, 90);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.addEventListener("change", () => this.render());
    // La main passe avant l'animation de la vue.
    this.controls.addEventListener("start", () => this.motion && (this.motion.travel = null));

    window.addEventListener(THEME, () => this.applyTheme());
    this.applyTheme();
    new ResizeObserver(() => this.resize()).observe(container);
    this.resize();
    this.listenForClicks();
  }

  // On ne dessine que quand quelque chose change : le Mac ne chauffe pas au repos.
  render() {
    if (this.pending) return;
    this.pending = requestAnimationFrame(() => {
      this.pending = null;
      // Page quittée : `resize` redessinera au retour.
      if (this.container.clientWidth) this.draw();
    });
  }

  // Des pièces ont bougé, ou changé de couleur ou de visibilité. Pour la vue seule : `render`.
  refresh() {
    this.stale = true;
    this.render();
  }

  draw() {
    if (this.stale) {
      this.stale = false;
      for (const [shown, batches] of [[this.model, this.batches], [this.plate, this.plateBatches]]) {
        if (!batches) continue;
        batches.visible = shown.visible;
        if (!shown.visible) continue;
        shown.updateMatrixWorld();
        batches.sync();
      }
    }
    this.renderer.render(this.scene, this.camera);
  }

  applyTheme() {
    this.scene.background = new THREE.Color(isDark() ? 0x15202a : 0xedf3f8);
    if (this.grid) this.drawGrid();
    if (this.grid && (this.plate || this.booklet)) this.grid.visible = false;
    if (this.plate) this.bed.material.color.set(bedColor());
    this.render();
  }

  resize() {
    const { clientWidth: width, clientHeight: height } = this.container;
    if (!width || !height) return;
    this.renderer.setSize(width, height);
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    this.render();
  }

  async load(ldraw, bricks) {
    const loader = new LDrawLoader();
    loader.setConditionalLineMaterial(OutlineMaterial);
    loader.addDefaultMaterials();
    prepareOnce(loader.partsCache);
    const group = await new Promise((resolve, reject) => loader.parse(ldraw, resolve, reject));
    // LDrawLoader saute en silence une pièce illisible : mieux vaut un refus
    // qu'un modèle incomplet qu'on pourrait valider.
    const shown = group.children.filter((child) => child.isGroup).length;
    if (shown !== bricks.length) {
      throw new Error(`${bricks.length - shown} pièce(s) illisible(s) sur ${bricks.length}`);
    }
    // LDraw : Y vers le bas, en LDU. Ici : Y vers le haut, en mm, le fond vers −Z.
    group.rotation.x = Math.PI;
    group.scale.setScalar(LDU);
    group.updateMatrix();
    group.matrixAutoUpdate = false;
    group.userData.upright = group.matrix.clone();
    return { group, bricks };
  }

  // `flat` : pièces posées à plat. Vues de loin par milliers, leurs arêtes noires
  // cacheraient les couleurs.
  show({ group, bricks }, flat = false) {
    this.clear();
    this.flat = flat;
    if (flat) group.traverse((object) => object.isLine && (object.visible = false));
    this.model = group;
    // Un groupe par brique, dans l'ordre du fichier.
    this.pieces = group.children
      .filter((child) => child.isGroup)
      .map((object, index) => ({
        object, index, brick: bricks[index],
        home: object.position.clone(), upright: object.quaternion.clone(),
      }));
    this.batches = new Batches(this.pieces.map(({ object }) => object));
    this.scene.add(this.batches);
    group.updateMatrixWorld(true);
    this.bounds = new THREE.Box3().setFromObject(group);
    this.layoutCenter = this.bounds.getCenter(new THREE.Vector3());
    group.worldToLocal(this.layoutCenter);
    this.drawGrid();
    this.setExplosion(this.explosion);
    this.recenter();
  }

  // Forme lisse : des volumes colorés, en mm, Z vers le haut. Ni pièce, ni étape.
  showShape({ solids }) {
    this.clear();
    this.flat = false;
    const group = new THREE.Group();
    for (const { color, vertices, faces } of solids) {
      const indexed = new THREE.BufferGeometry();
      indexed.setAttribute("position", new THREE.BufferAttribute(new Float32Array(bytes(vertices)), 3));
      indexed.setIndex(new THREE.BufferAttribute(new Uint32Array(bytes(faces)), 1));
      // Arrondis lissés, arêtes franches gardées.
      const smooth = toCreasedNormals(indexed, SMOOTH_ANGLE);
      indexed.dispose();
      const paint = new THREE.MeshStandardMaterial({ color, roughness: 0.55, side: THREE.DoubleSide });
      group.add(new THREE.Mesh(smooth, paint));
    }
    group.rotation.x = -Math.PI / 2;
    this.model = group;
    this.scene.add(group);
    this.bounds = new THREE.Box3().setFromObject(group);
    this.drawGrid();
    this.recenter();
  }

  // Plateau d'impression : les maillages du fichier à imprimer, à leur place.
  showPlate({ kinds, places }, color, [width, depth]) {
    this.closePlate();
    this.select(null);
    const group = new THREE.Group();
    const paint = new THREE.MeshStandardMaterial({ color, roughness: 0.55, flatShading: true });
    const edge = new THREE.LineBasicMaterial({
      color: new THREE.Color(color).getHSL({}).l < 0.25 ? 0xaab2b8 : 0x20262a,
    });
    const shapes = kinds.map(({ vertices, faces }) => {
      const shape = new THREE.BufferGeometry();
      shape.setAttribute("position", new THREE.BufferAttribute(new Float32Array(bytes(vertices)), 3));
      shape.setIndex(new THREE.BufferAttribute(new Uint32Array(bytes(faces)), 1));
      shape.computeVertexNormals();
      return { shape, edges: new THREE.EdgesGeometry(shape, 35) };
    });
    for (const [kind, x, y] of places) {
      const piece = new THREE.Group();
      piece.add(new THREE.Mesh(shapes[kind].shape, paint));
      piece.add(new THREE.LineSegments(shapes[kind].edges, edge));
      piece.position.set(x, y, 0);
      group.add(piece);
    }
    this.bed = new THREE.Mesh(
      new THREE.BoxGeometry(width, depth, 2),
      new THREE.MeshStandardMaterial({ color: bedColor() }),
    );
    this.bed.position.set(width / 2, depth / 2, -1.05);
    group.add(this.bed);
    // Imprimante : Z vers le haut, Y vers le fond. Ici : Y vers le haut, le fond vers −Z.
    group.rotation.x = -Math.PI / 2;
    this.plate = group;
    this.plateBatches = new Batches(group.children);
    this.scene.add(this.plateBatches);
    if (this.model) this.model.visible = this.grid.visible = false;
    this.stale = true;
    this.recenter();
  }

  closePlate() {
    if (!this.plate) return;
    this.plateBatches.dispose();
    this.plateBatches = null;
    this.plate.traverse((object) => {
      object.geometry?.dispose();
      object.material?.dispose();
    });
    this.plate = null;
    if (this.model) this.model.visible = this.grid.visible = true;
    this.stale = true;
    this.recenter();
  }

  clear() {
    this.settle();
    this.closePlate();
    this.booklet = null;
    this.unmark();
    this.select(null);
    this.focus(null);
    this.tint(null);
    if (!this.model) return;
    this.scene.remove(this.model);
    this.batches?.dispose();
    this.batches = null;
    this.model.traverse((object) => {
      object.geometry?.dispose();
      for (const material of [object.material ?? []].flat()) material.dispose();
    });
    this.model = null;
    this.pieces = [];
  }

  drawGrid() {
    if (this.grid) {
      this.scene.remove(this.grid);
      this.grid.dispose();
    }
    const size = this.bounds.getSize(new THREE.Vector3());
    const cells = 2 * Math.ceil(Math.max(size.x, size.z) / STUD / 2) + 8;
    const color = isDark() ? 0x2b3b49 : 0xc9d7e1;
    this.grid = new THREE.GridHelper(cells * STUD, cells, color, color);
    // Un carreau = un tenon, aligné sur la grille du modèle.
    const center = this.bounds.getCenter(new THREE.Vector3());
    this.grid.position.set(
      Math.round(center.x / STUD) * STUD,
      this.bounds.min.y - 0.05,
      Math.round(center.z / STUD) * STUD,
    );
    this.scene.add(this.grid);
  }

  recenter() {
    if (!this.model && !this.plate) return;
    if (this.model) this.model.updateMatrixWorld(true);
    const seen = this.plate || !this.pieces.length
      ? [this.plate ?? this.model]
      : this.pieces.filter(({ object }) => object.visible).map(({ object }) => object);
    const boxes = seen.map((object) => new THREE.Box3().setFromObject(object));
    const box = boxes.reduce((all, one) => all.union(one), new THREE.Box3());
    const sphere = box.getBoundingSphere(new THREE.Sphere());
    const vertical = THREE.MathUtils.degToRad(this.camera.fov / 2);
    const half = Math.min(vertical, Math.atan(Math.tan(vertical) * this.camera.aspect));
    const direction = this.booklet
      ? new THREE.Vector3(...this.booklet.look).negate()
      : new THREE.Vector3(-0.5, this.flat || this.plate ? 1.6 : 0.6, 0.85).normalize();
    // Une étape est cadrée au plus juste : sur un téléphone, chaque millimètre compte.
    const distance = this.booklet
      ? this.margin * this.closest(boxes, sphere.center, direction)
      : (sphere.radius * 1.15) / Math.sin(half);
    this.reach = sphere.radius;
    this.camera.position.copy(sphere.center).addScaledVector(direction, distance);
    this.camera.near = distance / 100;
    this.camera.far = distance * 20;
    this.camera.updateProjectionMatrix();
    this.controls.target.copy(sphere.center);
    this.controls.update();
    this.render();
  }

  lookFrom(position, target) {
    this.camera.position.copy(position);
    this.controls.target.copy(target);
    this.controls.update();
    this.render();
  }

  // Presque de face, à hauteur d'yeux : un visage.
  face() {
    const { target } = this.controls;
    const distance = this.camera.position.distanceTo(target);
    const direction = new THREE.Vector3(-0.35, 0.15, 1).normalize();
    this.lookFrom(target.clone().addScaledVector(direction, distance), target.clone());
  }

  // Plus petite distance d'où toutes les pièces, chacune dans sa boîte, tiennent à l'écran.
  closest(boxes, center, direction) {
    const view = new THREE.Matrix4().lookAt(direction, new THREE.Vector3(), this.camera.up).invert();
    const tall = Math.tan(THREE.MathUtils.degToRad(this.camera.fov / 2));
    const wide = tall * this.camera.aspect;
    let distance = 0;
    for (const corner of boxes.flatMap(corners)) {
      corner.sub(center).applyMatrix4(view);
      const need = Math.max(Math.abs(corner.x) / wide, Math.abs(corner.y) / tall);
      distance = Math.max(distance, corner.z + need);
    }
    return distance;
  }

  // Écarte les pièces depuis le centre ; la hauteur s'ouvre plus que les côtés,
  // pour voir les tenons entre deux couches.
  setExplosion(amount) {
    this.explosion = amount;
    const floor = Math.max(0, ...this.pieces.map((p) => p.home.y));
    for (const { object, home, upright } of this.pieces) {
      object.quaternion.copy(upright);
      object.position.set(
        home.x + (home.x - this.layoutCenter.x) * amount * 0.8,
        home.y + (home.y - floor) * amount * 1.5,
        home.z + (home.z - this.layoutCenter.z) * amount * 0.8,
      );
    }
    this.refresh();
  }

  // Fait tourner les pièces mobiles autour de leur axe (repère LDraw, comme les pièces).
  pose({ parts }, degrees) {
    if (this.explosion) this.setExplosion(0);
    for (const { origin, axis, pieces } of parts) {
      const center = new THREE.Vector3(...origin);
      const turn = new THREE.Quaternion().setFromAxisAngle(
        new THREE.Vector3(...axis).normalize(), THREE.MathUtils.degToRad(degrees),
      );
      for (const index of pieces) {
        const { object, home, upright } = this.pieces[index];
        object.position.copy(home).sub(center).applyQuaternion(turn).add(center);
        object.quaternion.multiplyQuaternions(turn, upright);
      }
    }
    this.refresh();
  }

  // Essaie d'autres couleurs sur l'image seulement : { code: "#rrggbb" }, ou `null` pour revenir.
  tint(changes) {
    this.select(null);
    this.focus(null);
    for (const [mesh, material] of this.tinted ?? []) mesh.material = material;
    for (const copy of this.paints?.values() ?? []) copy.dispose();
    this.tinted = new Map();
    this.paints = new Map();
    const painted = (material, code) => {
      if (String(material.userData.code) !== code) return material;
      if (!this.paints.has(material)) {
        const copy = material.clone();
        copy.color.set(changes[code]);
        this.paints.set(material, copy);
      }
      return this.paints.get(material);
    };
    for (const { object, brick } of changes ? this.pieces : []) {
      const code = String(brick.color_code);
      if (!(code in changes)) continue;
      object.traverse((mesh) => {
        if (!mesh.isMesh) return;
        this.tinted.set(mesh, mesh.material);
        mesh.material = Array.isArray(mesh.material)
          ? mesh.material.map((one) => painted(one, code))
          : painted(mesh.material, code);
      });
    }
    this.refresh();
  }

  setStep(step) {
    for (const { object, brick } of this.pieces) object.visible = brick.step <= step;
    if (this.selected && !this.selected.object.visible) this.select(null);
    this.refresh();
  }

  // Étape de la notice : pièces déjà posées, arêtes orange sur les nouvelles, vue du papier.
  // `animate` : les pièces arrivent une à une. Promet `true` si l'étape est allée au bout.
  showBooklet(step, animate = false) {
    this.settle();
    const before =
      this.booklet && this.booklet.letter === step.letter
        ? { position: this.camera.position.clone(), target: this.controls.target.clone() }
        : null;
    this.select(null);
    this.unmark();
    this.setExplosion(0);
    this.booklet = step;
    const [shown, added] = [new Set(step.shown), new Set(step.added)];
    for (const { object, index } of this.pieces) {
      object.visible = shown.has(index);
      if (added.has(index)) this.mark(object);
    }
    this.place(new THREE.Matrix4().setFromMatrix3(new THREE.Matrix3().set(...step.turn)));
    this.grid.visible = false;
    this.recenter();
    return animate ? this.assemble(step, before) : Promise.resolve(true);
  }

  // Chaque geste part du côté d'où vient la pièce, comme la flèche du papier.
  assemble(step, before) {
    const far = Math.max(step.lift, Math.min(320, Math.max(60, (0.6 * this.reach) / LDU)));
    const moves = step.moves.map(({ pieces, from }) => ({
      pieces: pieces.map((index) => this.pieces[index]),
      away: new THREE.Vector3(...from).multiplyScalar(far),
    }));
    for (const { pieces } of moves) for (const { object } of pieces) object.visible = false;
    const travel = before && this.travelFrom(before);
    const wait = travel ? VIEW_MS : 0;
    const gap = Math.min(MOVE_MS * 0.8, 4000 / moves.length);
    return new Promise((resolve) => {
      const motion = { moves, travel, resolve };
      this.motion = motion;
      let start = null;
      const tick = (now) => {
        if (this.motion !== motion) return;
        start ??= now;
        const time = now - start;
        if (motion.travel) {
          motion.travel(easeOut(share(time, VIEW_MS)));
          if (time >= VIEW_MS) motion.travel = null;
        }
        moves.forEach(({ pieces, away }, rank) => {
          const since = time - wait - rank * gap;
          const left = 1 - easeOut(share(since, MOVE_MS));
          for (const { object, home } of pieces) {
            object.visible = since >= 0;
            object.position.copy(home).addScaledVector(away, left);
          }
        });
        this.refresh();
        if (time < wait + (moves.length - 1) * gap + MOVE_MS) requestAnimationFrame(tick);
        else this.settle(true);
      };
      requestAnimationFrame(tick);
      this.refresh();
    });
  }

  // Tourne autour du modèle, de la vue précédente à celle de l'étape.
  travelFrom({ position, target }) {
    const goal = { position: this.camera.position.clone(), target: this.controls.target.clone() };
    const turn = (from) => new THREE.Spherical().setFromVector3(from.position.clone().sub(from.target));
    const [a, b] = [turn({ position, target }), turn(goal)];
    // Par le plus court chemin.
    a.theta += Math.round((b.theta - a.theta) / (2 * Math.PI)) * 2 * Math.PI;
    const travel = (t) => {
      const { lerp } = THREE.MathUtils;
      const now = new THREE.Spherical(
        lerp(a.radius, b.radius, t),
        lerp(a.phi, b.phi, t),
        lerp(a.theta, b.theta, t),
      );
      this.controls.target.lerpVectors(target, goal.target, t);
      this.camera.position.setFromSpherical(now).add(this.controls.target);
      this.controls.update();
    };
    travel(0);
    return travel;
  }

  // Fin du mouvement, ou coupure nette : tout est à sa place.
  settle(done = false) {
    const motion = this.motion;
    if (!motion) return;
    this.motion = null;
    motion.travel?.(1);
    for (const { pieces } of motion.moves) {
      for (const { object, home } of pieces) {
        object.visible = true;
        object.position.copy(home);
      }
    }
    this.refresh();
    motion.resolve(done);
  }

  // Vignettes sur fond transparent, une par groupe de pièces (rangs dans le modèle) : une pièce
  // seule est remise droite, un sous-ensemble reste tel qu'il sera posé.
  // Dessinées d'un coup dans la même toile, avant que l'écran ne se rafraîchisse.
  thumbnails(groups, size = 144) {
    const scene = new THREE.Scene();
    for (const light of this.scene.children.filter((child) => child.isLight)) scene.add(light.clone());
    const stand = new THREE.Group();
    stand.rotation.x = Math.PI;
    scene.add(stand);
    const camera = new THREE.OrthographicCamera();
    const look = new THREE.Vector3(-0.5, 0.6, 0.85).normalize();
    const paper = document.createElement("canvas");
    paper.width = paper.height = size;
    const ink = paper.getContext("2d");
    const ratio = this.renderer.getPixelRatio();
    this.renderer.setPixelRatio(1);
    this.renderer.setSize(size, size, false);
    const pictures = groups.map((group) => {
      for (const index of group) {
        const { object, home } = this.pieces[index];
        const piece = object.clone();
        piece.visible = true;
        piece.position.copy(home);
        if (group.length === 1) piece.quaternion.identity();
        stand.add(piece);
      }
      stand.updateMatrixWorld(true);
      const box = new THREE.Box3().setFromObject(stand);
      const { center, radius } = box.getBoundingSphere(new THREE.Sphere());
      camera.position.copy(center).addScaledVector(look, radius * 3);
      camera.lookAt(center);
      camera.updateMatrixWorld();
      // Au plus juste : la moitié de la plus grande étendue à l'écran.
      let half = 0;
      for (const corner of corners(box)) {
        corner.applyMatrix4(camera.matrixWorldInverse);
        half = Math.max(half, Math.abs(corner.x), Math.abs(corner.y));
      }
      half *= 1.04;
      Object.assign(camera, { left: -half, right: half, top: half, bottom: -half });
      Object.assign(camera, { near: radius, far: radius * 5 });
      camera.updateProjectionMatrix();
      this.renderer.render(scene, camera);
      ink.clearRect(0, 0, size, size);
      ink.drawImage(this.renderer.domElement, 0, 0);
      stand.clear();
      return paper.toDataURL();
    });
    this.renderer.setPixelRatio(ratio);
    this.resize();
    this.draw();
    return pictures;
  }

  closeBooklet() {
    this.settle();
    this.booklet = null;
    this.unmark();
    for (const { object } of this.pieces) object.visible = true;
    this.place(new THREE.Matrix4());
    this.grid.visible = true;
    this.recenter();
  }

  place(turn) {
    this.model.matrix.multiplyMatrices(turn, this.model.userData.upright);
    this.model.updateMatrixWorld(true);
    this.stale = true;
  }

  mark(object) {
    this.marker ??= new THREE.LineBasicMaterial({ color: 0xff6a00 });
    object.traverse((line) => {
      if (!line.isLineSegments || line.isConditionalLine) return;
      this.marked.set(line, line.material);
      line.material = Array.isArray(line.material)
        ? line.material.map(() => this.marker)
        : this.marker;
    });
  }

  unmark() {
    for (const [line, material] of this.marked ?? []) line.material = material;
    this.marked = new Map();
    this.stale = true;
  }

  // Estompe tout sauf ces pièces (rangs dans le modèle) ; `null` : tout redevient normal.
  focus(indices) {
    this.select(null);
    for (const [mesh, material] of this.dimmed ?? []) mesh.material = material;
    for (const copy of this.ghosts?.values() ?? []) copy.dispose();
    this.dimmed = new Map();
    this.ghosts = new Map(); // une copie par matériau, partagée par toutes les pièces
    const ghost = (material) => {
      if (!this.ghosts.has(material)) {
        const copy = material.clone();
        copy.transparent = true;
        copy.opacity = 0.1;
        copy.depthWrite = false;
        this.ghosts.set(material, copy);
      }
      return this.ghosts.get(material);
    };
    for (const { object, index } of this.pieces) {
      if (!indices || indices.has(index)) continue;
      object.traverse((mesh) => {
        if (!mesh.isMesh && !mesh.isLine) return;
        this.dimmed.set(mesh, mesh.material);
        mesh.material = Array.isArray(mesh.material)
          ? mesh.material.map(ghost)
          : ghost(mesh.material);
      });
    }
    this.refresh();
  }

  listenForClicks() {
    const canvas = this.renderer.domElement;
    const raycaster = new THREE.Raycaster();
    let down = null;
    canvas.addEventListener("pointerdown", (event) => (down = [event.clientX, event.clientY]));
    canvas.addEventListener("pointerup", (event) => {
      if (!down || event.button !== 0) return;
      const moved = Math.hypot(event.clientX - down[0], event.clientY - down[1]);
      if (moved > CLICK_TOLERANCE) return;
      const rect = canvas.getBoundingClientRect();
      const pointer = new THREE.Vector2(
        ((event.clientX - rect.left) / rect.width) * 2 - 1,
        1 - ((event.clientY - rect.top) / rect.height) * 2,
      );
      raycaster.setFromCamera(pointer, this.camera);
      this.select(this.pieceAt(raycaster));
    });
  }

  pieceAt(raycaster) {
    if (this.plate) return null;
    let best = null;
    for (const piece of this.pieces) {
      if (!piece.object.visible) continue;
      const hit = raycaster.intersectObject(piece.object).find((h) => h.object.isMesh);
      if (hit && (!best || hit.distance < best.distance)) best = { piece, distance: hit.distance };
    }
    return best?.piece ?? null;
  }

  select(piece) {
    if (this.selected) {
      for (const [mesh, material] of this.selected.materials) {
        for (const copy of [mesh.material].flat()) copy.dispose();
        mesh.material = material;
      }
    }
    this.selected = null;
    if (piece) {
      const materials = new Map();
      piece.object.traverse((mesh) => {
        if (!mesh.isMesh) return;
        materials.set(mesh, mesh.material);
        // Les pièces identiques partagent leur matériau : on en colore une copie.
        const highlight = (material) => {
          const copy = material.clone();
          copy.emissive?.set(0x2f8fff);
          copy.emissiveIntensity = 0.55;
          return copy;
        };
        mesh.material = Array.isArray(mesh.material)
          ? mesh.material.map(highlight)
          : highlight(mesh.material);
      });
      this.selected = { ...piece, materials };
    }
    this.onSelect(piece?.brick ?? null);
    this.refresh();
  }
}
