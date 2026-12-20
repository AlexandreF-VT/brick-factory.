import * as THREE from "three";

// Cotes par défaut (mm), identiques à brick_factory.parts.nominal.
export const DEFAULT_NOMINAL = {
  pitch: 8.0,
  gap_per_side: 0.1,
  brick_height: 9.6,
  plate_height: 3.2,
  stud_diameter: 4.8,
  stud_height: 1.7,
};

// Brique simplifiée (corps + tenons) pour l'aperçu. La vraie géométrie viendra
// des fichiers LDraw du moteur, chargés par LDrawLoader (P2).
export function buildBrick(nominal, studsX = 2, studsY = 4, color = 0xc91a09) {
  const n = { ...DEFAULT_NOMINAL, ...nominal };
  const width = studsX * n.pitch - 2 * n.gap_per_side;
  const length = studsY * n.pitch - 2 * n.gap_per_side;
  const material = new THREE.MeshStandardMaterial({ color, roughness: 0.35 });
  const group = new THREE.Group();

  const body = new THREE.Mesh(new THREE.BoxGeometry(width, n.brick_height, length), material);
  body.position.y = n.brick_height / 2;
  group.add(body);

  const r = n.stud_diameter / 2;
  const studGeometry = new THREE.CylinderGeometry(r, r, n.stud_height, 48);
  for (let i = 0; i < studsX; i++) {
    for (let j = 0; j < studsY; j++) {
      const stud = new THREE.Mesh(studGeometry, material);
      stud.position.set(
        (i - (studsX - 1) / 2) * n.pitch,
        n.brick_height + n.stud_height / 2,
        (j - (studsY - 1) / 2) * n.pitch,
      );
      group.add(stud);
    }
  }
  return group;
}
