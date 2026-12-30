// Dessin groupé : les pièces identiques, de même couleur, partent en un seul ordre à la carte
// graphique. Sans cela, le processeur en prépare trois par brique (faces, arêtes, contours)
// et par image : plus de 7 000 pour un modèle de 2 400 briques.
import * as THREE from "three";
import { LDrawConditionalLineMaterial } from "three/addons/materials/LDrawConditionalLineMaterial.js";

// Contours LDraw : le nuanceur de three.js ne connaît pas le dessin groupé.
export class OutlineMaterial extends LDrawConditionalLineMaterial {
  constructor(parameters) {
    super(parameters);
    this.vertexShader = this.vertexShader
      .replace("void main() {", `void main() {
        mat4 placed = modelViewMatrix;
        #ifdef USE_INSTANCING
          placed = modelViewMatrix * instanceMatrix;
        #endif`)
      .replaceAll("modelViewMatrix * vec4(", "placed * vec4(");
  }
}

// three.js n'a pas de lignes groupées, mais son moteur de rendu les dessine : il ne regarde
// que ces champs.
class InstancedLines extends THREE.LineSegments {
  constructor(geometry, material, capacity) {
    super(geometry, material);
    this.isInstancedMesh = true;
    this.instanceMatrix = new THREE.InstancedBufferAttribute(new Float32Array(16 * capacity), 16);
    this.instanceColor = this.morphTexture = null;
  }

  dispose() {
    this.dispatchEvent({ type: "dispose" });
  }
}

const isClear = (material) => [material].flat().some((one) => one.transparent);
const keyOf = ({ geometry, material }) =>
  `${geometry.id}/${[material].flat().map((one) => one.id).join()}`;

// Montre des pièces laissées hors de la scène. Elles restent la référence : place, couleur,
// visibilité, clics. `sync` recopie leur état ; tourner la vue n'en a pas besoin.
export class Batches extends THREE.Group {
  constructor(pieces) {
    super();
    this.leaves = [];
    for (const piece of pieces) {
      piece.traverse((leaf) => {
        if (leaf.isMesh || leaf.isLine) this.leaves.push({ leaf, piece, material: null });
      });
    }
    this.batches = new Map();
  }

  sync() {
    for (const batch of this.batches.values()) batch.leaves.length = 0;
    for (const entry of this.leaves) {
      const { leaf, piece } = entry;
      if (!piece.visible || !leaf.visible) {
        if (entry.alone) entry.alone.visible = false;
        continue;
      }
      if (entry.material !== leaf.material) this.sort(entry);
      if (entry.alone) {
        entry.alone.visible = true;
        entry.alone.matrix.copy(leaf.matrixWorld);
        entry.alone.matrixWorldNeedsUpdate = true;
      } else {
        entry.batch.leaves.push(leaf);
      }
    }
    for (const batch of this.batches.values()) this.fill(batch);
  }

  // Une pièce transparente reste seule : three.js doit les dessiner de la plus loin à la plus
  // proche. Une pièce en miroir aussi : ses faces sont retournées.
  sort(entry) {
    const { leaf } = entry;
    entry.material = leaf.material;
    entry.alone?.removeFromParent();
    entry.alone = entry.batch = null;
    if (isClear(leaf.material) || leaf.matrixWorld.determinant() < 0) {
      entry.alone = leaf.isMesh
        ? new THREE.Mesh(leaf.geometry, leaf.material)
        : new THREE.LineSegments(leaf.geometry, leaf.material);
      entry.alone.matrixAutoUpdate = false;
      this.add(entry.alone);
      return;
    }
    const key = keyOf(leaf);
    if (!this.batches.has(key)) this.batches.set(key, { leaves: [], drawn: null });
    entry.batch = this.batches.get(key);
  }

  fill(batch) {
    const { leaves } = batch;
    if (!leaves.length) {
      // Pièces cachées, ou couleur d'un instant (sélection, essai) dont le matériau n'existe plus.
      this.drop(batch);
      return;
    }
    if (!batch.drawn || batch.drawn.instanceMatrix.count < leaves.length) {
      const room = batch.drawn ? 2 * leaves.length : leaves.length; // les étapes en ajoutent peu à peu
      this.drop(batch);
      const [{ geometry, material, isMesh }] = leaves;
      batch.drawn = new (isMesh ? THREE.InstancedMesh : InstancedLines)(geometry, material, room);
      batch.drawn.frustumCulled = false;
      this.add(batch.drawn);
    }
    const { instanceMatrix } = batch.drawn;
    batch.drawn.count = leaves.length;
    leaves.forEach((leaf, rank) => leaf.matrixWorld.toArray(instanceMatrix.array, 16 * rank));
    instanceMatrix.needsUpdate = true;
  }

  drop(batch) {
    batch.drawn?.removeFromParent();
    batch.drawn?.dispose();
    batch.drawn = null;
  }

  dispose() {
    this.removeFromParent();
    for (const batch of this.batches.values()) this.drop(batch);
    this.batches.clear();
  }
}
