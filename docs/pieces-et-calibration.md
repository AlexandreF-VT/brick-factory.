# Pièces paramétriques et calibration (P1)

## Deux niveaux de géométrie

1. **Nominal** (`parts/nominal.py`) : les cotes LEGO théoriques, jamais modifiées.
2. **Fabrication** (`geometry/fabrication.py`) : ce qui sépare la cote théorique
   de la cote imprimée :
   - des **décalages** de serrage, en mm, sur le diamètre ou la largeur de
     l'élément (`stud`, `tube`, `pin`, `rib`, `technic_hole`, `axle`,
     `axle_hole`, `technic_pin`, `bar`, `clip`). Un décalage **positif rend
     toujours plus serré** ;
   - un **chanfrein d'entrée** sur les tenons et une compensation du **pied
     d'éléphant** (arête basse) ;
   - la **compensation du retrait** de l'ABS, appliquée au maillage (échelle
     XY et Z), pour que la CAO reste exacte.

Les réglages viennent, par ordre de priorité, d'un profil calibré
(`profiles/calibrations/*.toml`), sinon du profil filament (retrait de départ
0,65 %, chanfreins 0,2 mm), ou de `--nominal` pour la géométrie pure.

## Pièces

`bf part list` affiche le catalogue (106 pièces, vagues 1 à 3) :

| Famille | Exemples | Construction |
|---|---|---|
| Briques, plaques, tuiles | 1×1 à 2×10, plaques jusqu'à 16×16, briques hautes | coque à parois de 1,2 mm, nervures de 0,7 mm qui touchent les tenons, tubes (2×N) ou plots (1×N) |
| Rondes | brique 1×1 et 2×2, plaque, tuile | cylindre, douille (1×1) ou encoches pour les tenons d'angle (2×2) |
| Pentes | 45° 2×1 à 2×4, 33° 3×1 à 3×4, inversées | profil extrudé, dessous creux sous la partie inclinée |
| Pentes courbes | 2×1, 2×2 (2 plaques de haut) | quart d'ellipse bombé, dessous creux |
| Arches | 1×4, 1×6, 1×6×2 | ouverture en demi-ellipse, piles creuses à nervures |
| Technic | briques 1×2 à 1×16, axes 3 à 12, pin | trous Ø 4,8 avec lamage 6,2 × 0,9 à 5,8 mm du bas ; axes en croix arrondis au Ø 4,8, 0,4 mm plus courts que leur nombre de tenons, bouts biseautés |
| Spéciales | brique 1×1 à tenon latéral, plaque à clip, plaque à poignée | tenon latéral à 5,6 mm, clip en U, barre Ø 3,2 |

Repère : X largeur, Y longueur, Z vers le haut, origine au centre du dessous.

`bf part verify` construit tout le catalogue, vérifie chaque maillage (fermé,
orienté, volume) et compare son encombrement à la pièce LDraw correspondante
(bibliothèque installée par `bf setup ldraw`). Les pièces LDraw n'ont pas le
jeu de 0,1 mm par côté, et leurs tenons font 1,6 mm de haut contre 1,7 chez
nous : la comparaison en tient compte (tolérance 0,35 mm). Au 21/12/2026, les
106 pièces sont conformes.

Limites connues : le pin Technic est simplifié (fûts fendus, sans bourrelet de
friction) ; les pièces rondes, pentes et spéciales ont la bonne enveloppe mais
pas tous les détails intérieurs des pièces LEGO.

## Pièces LDraw sans modèle paramétrique

`bf part build <numéro LDraw>` marche aussi pour une pièce absente du
catalogue (bibliothèque LDraw installée) : la pièce LDraw est convertie en
maillage, puis

1. ses primitives de connexion (`stud.dat` tenon, `stud4.dat`/`stud4a.dat`
   tube, `stud3.dat` plot) sont **retirées** et **remplacées** par nos
   connecteurs, avec les décalages du profil de calibration ;
2. les faces extérieures sont rentrées du jeu de 0,1 mm par côté (LDraw est
   au pas exact) ;
3. le retrait est compensé comme pour les pièces paramétriques.

`--from-ldraw` force la conversion d'une pièce qui a aussi un modèle
paramétrique (pour comparer). Les pièces LDraw dont le maillage est fermé
(briques simples) sont fusionnées en un seul solide (manifold3d) ; les autres
(pentes, arches…) restent des volumes qui se recouvrent, que Bambu Studio
répare et fusionne à l'ouverture : la commande l'indique. Les autres
primitives (tenons creux, tenons latéraux de certaines pièces) gardent la
géométrie LDraw. Le lecteur LDraw est le nôtre ; ldr_tools n'a toujours pas
de paquet Python installable.

## Éprouvettes M1 à M4

Pour noter les éprouvettes et laisser les réglages se corriger, passe par la page
« Calibration » de l'app : voir [calibration-et-imprimante.md](calibration-et-imprimante.md). La
commande ci-dessous écrit seulement les fichiers, pour les imprimer soi-même.

```bash
uv run bf calibration generate all          # M1, M2 et M3
uv run bf calibration generate M1 --center stud=0.05 --step 0.01 --count 5   # grille fine
```

Sortie dans `projects/calibration/<modèle>/` : un STL par éprouvette, un 3MF
par plateau (objets nommés par leur code, rangés sur 256 × 256 mm), le
manifeste (`manifeste.json`), la fiche de mesures (`fiche_mesures.csv`,
séparateur « ; ») et un `LISEZMOI.md`.

| Modèle | Codes | Variable | Grille | Éprouvette |
|---|---|---|---|---|
| M1 | S1–S9 | tenons | −0,10 à +0,10, pas 0,025 | brique 2×2 à dessous plein |
| M1 | T1–T9 | tubes | idem | brique 2×2 lisse, dessous ouvert |
| M1 | P1–P9 | plots 1×N | idem | brique 1×4 lisse |
| M1 | R1–R3 | nervures | −0,1 / 0 / +0,1 | brique 2×2 lisse |
| M1 | …b | les mêmes, imprimées tenons en bas | | supports sous les tenons |
| M2 | H1–H9 | trous Technic | −0,10 à +0,10 | brique Technic 1×4 |
| M2 | A1–A9 | axes | idem | axe 4 avec étiquette |
| M2 | X1–X9 | trous en croix | idem | bloc à 3 trous en croix |
| M2 | N1–N5 | pins | −0,10 à +0,10, pas 0,05 | pin ; repère = nombre d'encoches du collet |
| M3 | B1–B5 | barres | pas 0,05 | plaque 1×2 à poignée |
| M3 | C1–C5 | clips | pas 0,05 | plaque 1×1 à clip |
| M3 | L1–L3 | retrait | — | plaques 2×16, 6×16, 16×16 |
| M3 | G1–G6 | formes | — | tuile, pentes, pente inversée, SNOT, ronde |
| M4 | Q1–Q10 | répétabilité | — | brique 2×4 au réglage retenu |
| M4 | K1–K10 | répétabilité | — | plaque 2×2 au réglage retenu |

Démarche en entonnoir (plan v3, section 11.3) : grille large d'abord, puis
grille fine centrée sur le meilleur résultat (`--center`), puis la meilleure
valeur en 0,08 / 0,12 / 0,16 mm de hauteur de couche.
