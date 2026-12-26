// Scène 3D : chargement LDraw, sélection, vue éclatée, étapes.
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { LDrawLoader } from "three/addons/loaders/LDrawLoader.js";
import { LDrawConditionalLineMaterial } from "three/addons/materials/LDrawConditionalLineMaterial.js";
import { toCreasedNormals } from "three/addons/utils/BufferGeometryUtils.js";

const SMOOTH_ANGLE = Math.PI / 6;
const LDU = 0.4; // mm
const STUD = 8; // mm
const CLICK_TOLERANCE = 5; // px : au-delà, c'est une rotation de la vue

const bytes = (text) => Uint8Array.from(atob(text), (c) => c.charCodeAt(0)).buffer;

export class Stage {
  constructor(container, onSelect) {
    this.container = container;
    this.onSelect = onSelect;
    this.pieces = [];
    this.selected = null;
    this.explosion = 0;

    this.renderer = new THREE.WebGLRenderer({ antialias: true });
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

    this.dark = window.matchMedia("(prefers-color-scheme: dark)");
    this.dark.addEventListener("change", () => this.applyTheme());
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
      this.renderer.render(this.scene, this.camera);
    });
  }

  applyTheme() {
    this.scene.background = new THREE.Color(this.dark.matches ? 0x15202a : 0xedf3f8);
    if (this.grid) this.drawGrid();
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
    loader.setConditionalLineMaterial(LDrawConditionalLineMaterial);
    loader.addDefaultMaterials();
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
    this.scene.add(group);
    // Un groupe par brique, dans l'ordre du fichier.
    this.pieces = group.children
      .filter((child) => child.isGroup)
      .map((object, index) => ({
        object, index, brick: bricks[index],
        home: object.position.clone(), upright: object.quaternion.clone(),
      }));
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
    const bed = new THREE.Mesh(
      new THREE.BoxGeometry(width, depth, 2),
      new THREE.MeshStandardMaterial({ color: this.dark.matches ? 0x3d5061 : 0xb7c8d5 }),
    );
    bed.position.set(width / 2, depth / 2, -1.05);
    group.add(bed);
    // Imprimante : Z vers le haut, Y vers le fond. Ici : Y vers le haut, le fond vers −Z.
    group.rotation.x = -Math.PI / 2;
    this.plate = group;
    this.scene.add(group);
    if (this.model) this.model.visible = this.grid.visible = false;
    this.recenter();
  }

  closePlate() {
    if (!this.plate) return;
    this.scene.remove(this.plate);
    this.plate.traverse((object) => {
      object.geometry?.dispose();
      object.material?.dispose();
    });
    this.plate = null;
    if (this.model) this.model.visible = this.grid.visible = true;
    this.recenter();
  }

  clear() {
    this.closePlate();
    this.booklet = null;
    this.unmark();
    this.select(null);
    this.focus(null);
    this.tint(null);
    if (!this.model) return;
    this.scene.remove(this.model);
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
    const color = this.dark.matches ? 0x2b3b49 : 0xc9d7e1;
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
    const box = new THREE.Box3();
    if (this.plate) {
      box.setFromObject(this.plate);
    } else {
      this.model.updateMatrixWorld(true);
      if (!this.pieces.length) box.setFromObject(this.model);
      for (const { object } of this.pieces) if (object.visible) box.expandByObject(object);
    }
    const sphere = box.getBoundingSphere(new THREE.Sphere());
    const vertical = THREE.MathUtils.degToRad(this.camera.fov / 2);
    const half = Math.min(vertical, Math.atan(Math.tan(vertical) * this.camera.aspect));
    const distance = (sphere.radius * 1.15) / Math.sin(half);
    const direction = this.booklet
      ? new THREE.Vector3(...this.booklet.look).negate()
      : new THREE.Vector3(-0.5, this.flat || this.plate ? 1.6 : 0.6, 0.85).normalize();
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
    this.render();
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
    this.render();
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
    this.render();
  }

  setStep(step) {
    for (const { object, brick } of this.pieces) object.visible = brick.step <= step;
    if (this.selected && !this.selected.object.visible) this.select(null);
    this.render();
  }

  // Étape de la notice : pièces déjà posées, arêtes orange sur les nouvelles, vue du papier.
  showBooklet(step) {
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
  }

  closeBooklet() {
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
    this.render();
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
    this.render();
  }
}
