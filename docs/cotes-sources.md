# Cotes nominales : sources (21/12/2026)

Les cotes de `src/brick_factory/parts/nominal.py` ont été recoupées entre six
sources publiées, au lieu d'une mesure au pied à coulisse. Valeurs en mm.

| Cote | Retenue | Fourchette publiée | Accord |
|---|---|---|---|
| Pas (entraxe des tenons) | 8,0 | 7,986–8,0 | toutes (7,986 ± 0,002 mesuré par R. Munafo) |
| Jeu par côté | 0,1 | 0,1 | toutes (largeur = 8 × n − 0,2 ; σ 0,016 sur 48 mesures) |
| Hauteur brique / plaque | 9,6 / 3,2 | 9,56–9,6 / 3,19–3,2 | toutes |
| Ø tenon | 4,8 | 4,8–5 | 5 sources sur 6 (5 = valeur approchée) |
| Hauteur de tenon | 1,7 | 1,6–1,8 | divergent |
| Paroi 2×N | 1,2 | 1,2–1,6 | divergent ; ~1,5 sur les 1×N et plaques |
| Dessus | 1,0 | 1,0–1,6 | divergent ; sans effet sur le serrage |
| Ø extérieur du tube | 6,51 | 6,31–6,51 | divergent ; 6,51 = contact exact avec 4 tenons |
| Ø intérieur du tube | 4,8 | 4,8 | même Ø que les trous Technic |
| Ø plot des 1×N | 3,2 | 3,14–3,2 | 3,2 = contact exact entre 2 tenons ; barre 3,18 |
| Trou Technic | 4,8 ; lamage 6,2 × 0,9 ; axe à 5,8 | — | LEGO.scad, Orionrobots |
| Axe en croix | 4,8 ; branches 1,8 | 4,8–5 ; 1,8–2,0 | divergent, à vérifier en P1 (vague 3) |
| Longueur d'un axe de N | N × 8 − 0,4 ; bouts biseautés | N × 8 − 0,3 à − 0,8 | LDraw (révision 2025-09) ; mesures de M. Richter sur 9 longueurs |

Les cotes qui divergent sont justement celles du serrage. Elles seront réglées
par la plaque de calibration M1 (grille de tolérances testée contre de vraies
LEGO), ce qui est plus fiable qu'une valeur publiée ou qu'une mesure au pied à
coulisse, précis à ±0,02–0,03 mm au mieux.

## Sources

- [LUGNET FAQ, dimensions (R. Munafo, J. Poskanzer)](https://www.lugnet.com/~330/FAQ/Build/dimensions)
- [C. Bartneck, LEGO brick dimensions and measurements](https://www.bartneck.de/2019/04/21/lego-brick-dimensions-and-measurements/comment-page-1/)
- [Forum LDraw, longueurs d'axes mesurées (M. M. Richter)](https://forums.ldraw.org/printthread.php?tid=27944)
- [Orionrobots, LEGO specifications](https://orionrobots.co.uk/wiki/lego_specifications.html)
- [Zoë Blade, LEGO brick dimensions](https://notebook.zoeblade.com/Lego_brick_dimensions.html)
- [LEGO.scad (cfinke)](https://github.com/cfinke/LEGO.scad)
- [Brick dimensions, LEGO stud dimensions](https://brick-dimensions.pages.dev/lego-stud-dimensions/)
