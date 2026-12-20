import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { buildBrick } from "./brick.js";

const container = document.getElementById("scene");
const statusEl = document.getElementById("status");

const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(window.devicePixelRatio);
container.appendChild(renderer.domElement);

const scene = new THREE.Scene();
scene.background = new THREE.Color(0xf2f2f2);
scene.add(new THREE.HemisphereLight(0xffffff, 0x444444, 2.0));
const sun = new THREE.DirectionalLight(0xffffff, 2.0);
sun.position.set(40, 80, 60);
scene.add(sun);
scene.add(new THREE.GridHelper(160, 20, 0xbbbbbb, 0xdddddd)); // grille au pas de 8 mm

const camera = new THREE.PerspectiveCamera(40, 1, 0.1, 2000);
camera.position.set(45, 40, 55);
const controls = new OrbitControls(camera, renderer.domElement);
controls.target.set(0, 5, 0);
controls.enableDamping = true;

function resize() {
  const { clientWidth: w, clientHeight: h } = container;
  renderer.setSize(w, h);
  camera.aspect = w / Math.max(h, 1);
  camera.updateProjectionMatrix();
}
window.addEventListener("resize", resize);
resize();

async function fetchJson(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`${url} : ${response.status}`);
  return response.json();
}

async function init() {
  let nominal = {};
  try {
    const health = await fetchJson("/api/health");
    nominal = await fetchJson("/api/nominal");
    statusEl.textContent = `moteur ${health.version} connecté`;
  } catch {
    statusEl.textContent = "moteur non joignable : cotes par défaut (lancer bf serve api)";
  }
  scene.add(buildBrick(nominal));
}

renderer.setAnimationLoop(() => {
  controls.update();
  renderer.render(scene, camera);
});

init();
