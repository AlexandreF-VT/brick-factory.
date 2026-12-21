# Fiche de mesure des cotes (facultative)

Facultatif depuis le 21/12/2026 : les cotes ont été recoupées entre sources publiées (`docs/cotes-sources.md`), et la calibration M1 réglera le serrage. Cette fiche reste utile pour vérifier un doute.

But initial : confirmer les cotes nominales de `parts/nominal.py` sur **10 vraies LEGO**
avant de dessiner les pièces (P1). Les écarts constatés ici corrigent la
géométrie *nominale* ; les réglages de l'imprimante viendront plus tard (M1).

## Méthode

- Pied à coulisse numérique, remis à zéro avant chaque série, pièces à température ambiante.
- **3 mesures** par cote, en tournant la pièce ; noter les trois valeurs (au 0,01 mm).
- Mesurer des pièces propres, non déformées, si possible de couleurs différentes.
- Tenons : mesurer le diamètre sur deux axes perpendiculaires.
- Tube inférieur : diamètre extérieur avec les becs extérieurs, intérieur avec les becs intérieurs.
- Hauteur : du dessous de la pièce au dessus de la surface (sans tenon), puis avec tenon.

## Pièces à mesurer

1. Brique 2×4 (3001)   2. Brique 2×2 (3003)   3. Brique 1×2 (3004)
4. Brique 1×4 (3010)   5. Plaque 2×4 (3020)   6. Plaque 1×2 (3023)
7. Tuile 1×2 (3069)    8. Brique ronde 1×1 (3062)
9. Poutre Technic 1×5 (32316)   10. Pin Technic avec friction (2780)

## Relevés

| Pièce | Cote | Nominal (mm) | M1 | M2 | M3 | Moyenne |
|---|---|---|---|---|---|---|
| 3001 | Longueur extérieure | 31,80 | | | | |
| 3001 | Largeur extérieure | 15,80 | | | | |
| 3001 | Hauteur sans tenon | 9,60 | | | | |
| 3001 | Ø tenon | 4,80 | | | | |
| 3001 | Hauteur de tenon | 1,70 | | | | |
| 3001 | Épaisseur de paroi | 1,20 | | | | |
| 3001 | Ø ext. tube inférieur | 6,51 | | | | |
| 3001 | Ø int. tube inférieur | 4,80 | | | | |
| 3003 | Côté extérieur | 15,80 | | | | |
| 3004 | Ø plot inférieur | 3,20 | | | | |
| 3010 | Longueur extérieure | 31,80 | | | | |
| 3020 | Hauteur sans tenon | 3,20 | | | | |
| 3023 | Hauteur sans tenon | 3,20 | | | | |
| 3069 | Hauteur | 3,20 | | | | |
| 3062 | Ø extérieur | 7,80 | | | | |
| 32316 | Ø trou Technic | 4,80 | | | | |
| 32316 | Entraxe des trous | 8,00 | | | | |
| 2780 | Ø pin | 4,80 | | | | |

Une fois remplie, donne la fiche à Claude : il mettra à jour `parts/nominal.py`
si un écart dépasse 0,05 mm sur la moyenne, et notera l'écart-type comme
référence pour la calibration.
