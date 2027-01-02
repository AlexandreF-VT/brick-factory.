// Vue 3D d'un set géant : des cubes de quelques centimètres, l'armature, une personne à côté.
// Pas de briques ici : il y en aurait des centaines de milliers.
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { isDark, THEME } from "./display.js";

const PERSON = 1.75; // m
const STEEL = 0x7d8a96;
// Effort des tenons, en part de ce qu'ils retiennent. 50 % est la limite retenue.
export const LOADS = [
  [0.25, "#9fb6c6", "moins de 25 %"],
  [0.505, "#e3b341", "de 25 à 50 %"],
  [Infinity, "#d0281a", "plus de 50 % : trop"],
];

const bytes = (text) => Uint8Array.from(atob(text), (c) => c.charCodeAt(0));

export class GiantView {
  constructor(container) {
    this.container = container;
    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.renderer.localClippingEnabled = true;
    container.prepend(this.renderer.domElement);
    this.scene = new THREE.Scene();
    this.scene.add(new THREE.HemisphereLight(0xffffff, 0x8d8d8d, 2.4));
    const sun = new THREE.DirectionalLight(0xffffff, 2.2);
    sun.position.set(-3, 6, 5);
    this.scene.add(sun);
    this.camera = new THREE.PerspectiveCamera(35, 1, 0.05, 200);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.addEventListener("change", () => this.render());
    window.addEventListener(THEME, () => this.applyTheme());
    new ResizeObserver(() => this.resize()).observe(container);
    this.applyTheme();
  }

  render() {
    if (this.pending) return;
    this.pending = requestAnimationFrame(() => {
      this.pending = null;
      if (this.container.clientWidth) this.renderer.render(this.scene, this.camera);
    });
  }

  applyTheme() {
    this.scene.background = new THREE.Color(isDark() ? 0x15202a : 0xedf3f8);
    this.grid?.material.color.set(isDark() ? 0x2b3b49 : 0xc9d7e1);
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

  clear() {
    if (!this.model) return;
    this.scene.remove(this.model, this.grid);
    for (const root of [this.model, this.grid]) {
      root.traverse((object) => {
        object.geometry?.dispose();
        object.material?.dispose();
        object.dispose?.();
      });
    }
    this.model = this.grid = null;
  }

  show(data) {
    this.clear();
    const places = new Uint16Array(bytes(data.places).buffer);
    const [colors, loads] = [bytes(data.colors), bytes(data.loads)];
    const [wide, deep, high] = data.size_m;
    const [cx, cy, cz] = data.cube_m;
    // De bas en haut : montrer les premiers étages, c'est dessiner les premiers cubes.
    const order = Uint32Array.from(loads.keys()).sort((a, b) => places[3 * a + 2] - places[3 * b + 2]);
    this.levels = Array.from(order, (i) => places[3 * i + 2]);
    this.perStorey = data.cubes_per_storey;
    this.model = new THREE.Group(); // moteur : Z vers le haut, Y vers le fond
    this.model.rotation.x = -Math.PI / 2;
    this.model.position.set(-wide / 2, 0, deep / 2);

    this.cut = new THREE.Plane(new THREE.Vector3(0, 0, -1), 1000);
    const paint = new THREE.MeshStandardMaterial({ roughness: 0.6, clippingPlanes: [this.cut] });
    this.cubes = new THREE.InstancedMesh(new THREE.BoxGeometry(cx, cy, cz), paint, order.length);
    const matrix = new THREE.Matrix4();
    order.forEach((i, rank) => {
      const [x, y, z] = places.subarray(3 * i, 3 * i + 3);
      this.cubes.setMatrixAt(rank, matrix.makeTranslation((x + 0.5) * cx, (y + 0.5) * cy, (z + 0.5) * cz));
    });
    this.cubes.computeBoundingSphere(); // avant d'en cacher
    const shades = data.palette.map((value) => new THREE.Color(value));
    const steps = LOADS.map(([, value]) => new THREE.Color(value));
    // Un léger écart d'un cube à l'autre : sans lui, le feuillage serait une tache unie.
    const grain = (rank) => 0.92 + 0.16 * ((rank * 0.618034) % 1);
    this.paints = {
      colors: Array.from(order, (i, rank) => shades[colors[i]].clone().multiplyScalar(grain(rank))),
      loads: Array.from(order, (i) => steps[LOADS.findIndex(([top]) => loads[i] / 200 <= top)]),
    };
    this.model.add(this.cubes);
    if (data.frame) this.drawFrame(data.frame);
    this.drawPerson(wide, deep);
    this.scene.add(this.model);

    const span = Math.ceil(Math.max(wide, deep) + 3);
    const color = isDark() ? 0x2b3b49 : 0xc9d7e1;
    this.grid = new THREE.GridHelper(span, span, 0xffffff, 0xffffff);
    this.grid.material.vertexColors = false;
    this.grid.material.color.set(color);
    this.scene.add(this.grid);

    const center = new THREE.Vector3(0, Math.max(high, PERSON) / 2, 0);
    const radius = Math.hypot(wide + 1.2, Math.max(high, PERSON)) / 2;
    const half = THREE.MathUtils.degToRad(this.camera.fov / 2);
    const narrow = Math.min(half, Math.atan(Math.tan(half) * this.camera.aspect));
    this.camera.position.copy(center).addScaledVector(new THREE.Vector3(-0.35, 0.18, 1).normalize(), (radius * 1.1) / Math.sin(narrow));
    this.controls.target.copy(center);
    this.controls.update();
    this.paint("colors");
    this.upTo(Infinity);
  }

  drawFrame({ mast, top, arms }) {
    const steel = new THREE.MeshStandardMaterial({ color: STEEL, roughness: 0.35, metalness: 0.5 });
    const up = new THREE.Vector3(0, 1, 0);
    this.bars = [];
    const bar = (from, to, radius) => {
      const way = new THREE.Vector3().subVectors(to, from);
      const mesh = new THREE.Mesh(new THREE.CylinderGeometry(radius, radius, way.length(), 10), steel);
      mesh.position.copy(from).addScaledVector(way, 0.5);
      mesh.quaternion.setFromUnitVectors(up, way.normalize());
      mesh.userData.z = Math.min(from.z, to.z);
      this.model.add(mesh);
      this.bars.push(mesh);
    };
    const [x, y] = mast;
    bar(new THREE.Vector3(x, y, 0), new THREE.Vector3(x, y, top), 0.035);
    for (const arm of arms) {
      const angle = THREE.MathUtils.degToRad(arm.angle);
      const end = new THREE.Vector3(x + arm.length * Math.cos(angle), y + arm.length * Math.sin(angle), arm.z);
      bar(new THREE.Vector3(x, y, arm.z), end, 0.014);
      for (const [rx, ry, rz] of arm.rods) {
        if (Math.abs(rz - arm.z) > 0.01) bar(new THREE.Vector3(rx, ry, arm.z), new THREE.Vector3(rx, ry, rz), 0.006);
      }
    }
  }

  drawPerson(wide, deep) {
    const paint = new THREE.MeshStandardMaterial({ color: 0xb58a5a, roughness: 0.8 });
    const person = new THREE.Group();
    const part = (geometry, x, z) => {
      const mesh = new THREE.Mesh(geometry, paint);
      mesh.rotation.x = Math.PI / 2;
      mesh.position.set(x, 0, z);
      person.add(mesh);
    };
    part(new THREE.CapsuleGeometry(0.16, 0.38, 4, 12), 0, 1.13);
    for (const side of [-1, 1]) {
      part(new THREE.CapsuleGeometry(0.075, 0.7, 4, 8), side * 0.09, 0.43);
      part(new THREE.CapsuleGeometry(0.05, 0.55, 4, 8), side * 0.23, 1.08);
    }
    part(new THREE.SphereGeometry(0.115, 16, 12), 0, PERSON - 0.115);
    person.position.set(wide + 0.6, deep / 2, 0);
    this.model.add(person);
  }

  paint(kind) {
    this.paints[kind].forEach((color, rank) => this.cubes.setColorAt(rank, color));
    this.cubes.instanceColor.needsUpdate = true;
    this.render();
  }

  // Structure montée jusqu'à cet étage compris.
  upTo(storey) {
    const top = storey * this.perStorey;
    const next = this.levels.findIndex((level) => level >= top);
    this.cubes.count = next < 0 ? this.levels.length : next;
    const reached = top * this.cubes.geometry.parameters.depth;
    for (const [rank, mesh] of (this.bars ?? []).entries()) mesh.visible = rank === 0 || mesh.userData.z < reached;
    this.render();
  }

  open(opened) {
    this.cut.constant = opened ? 0 : 1000;
    this.render();
  }
}
