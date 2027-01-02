# Sets géants : un arbre de 6 m, et s'il tient debout

Un set géant est une grande forme (0,5 à 10 m) construite avec des briques de taille normale.
L'app la creuse, calcule sa solidité une fois montée, puis la coupe en sections.

**Ce calcul est un prédimensionnement.** Au-dessus de 2 m, une chute peut tuer : faire vérifier
l'armature, le socle et les fixations par un ingénieur structure avant de monter.

## S'en servir

- Dans l'app : **Accueil**, « Un set géant ». Choisir un arbre, ou une forme ou un modèle déjà fait.
- Avec Claude : « Fais-moi un arbre géant de 6 m » (`giant_create`, `giant_status`, `giant_section`).
- Dans le Terminal : `uv run bf giant tree "Arbre géant" --height 6`, avec `--outdoor` dehors.

Le résultat donne le verdict, le poids, le nombre de pièces, le coût, la durée d'impression, la
liste d'acier et un plan de montage pour tableur. La 3D montre l'effort des tenons et s'ouvre en
deux sur l'armature. « Mettre en briques » fait d'une section un modèle ordinaire : notice,
plateaux, puis validation par Alexandre, comme toujours.

## Ordres de grandeur

Arbre d'office, parois de 2 tenons, calculé le 2 janvier 2027 :

| | Dedans | Dehors |
|---|---|---|
| Hauteur et largeur | 6 m, 3,3 m | 6 m, 3,3 m |
| Briques | 535 kg, environ 318 000 pièces, 773 sections | pareil |
| Socle | 1,5 m de côté, sans lest | 2,45 m de côté, 2 780 kg de lest |
| Charge au sol | 349 kg/m² | 610 kg/m² |
| Impression | environ 6 ans sans arrêt, une imprimante | pareil |

Pour comparer, l'arbre de la LEGO House mesure 15,68 m, compte 6 316 611 briques et pèse 20 t
avec son armature en acier
([LEGO House](https://legohouse.com/en-gb/press-releases/tree-of-creativity)).

## Ce qui est calculé

1. **Forme.** Cellules d'un tenon sur une brique de haut, évidées. Parois : 2 tenons au moins.
2. **Sections.** Étages de 12 briques, carrés de 64 tenons au plus, décalés d'un étage à l'autre
   pour croiser les joints. Un morceau que rien ne tiendrait est réuni à son voisin.
3. **Tenons.** Équilibre de blocs rigides (programme linéaire, même principe que le contrôle
   de stabilité). Un emboîtement ne doit pas dépasser la moitié de ce qu'il retient.
4. **Armature.** Un mât, des bras, des tiges. Des bras sont ajoutés là où les briques lâcheraient.
   L'acier prend toute la poussée.
5. **Renversement** (1,5 fois la poussée au moins), **écrasement** des briques du bas, **charge
   au sol**.

Jusqu'à 2 m, l'app essaie d'abord sans armature, puis collé. Au-dessus, elle demande toujours
une armature. Si rien ne tient, elle le dit et explique pourquoi.

## Hypothèses

| Valeur | Origine |
|---|---|
| Retenue d'un tenon : 0,98 N | mesurée sur de vraies LEGO ([BrickGPT](https://arxiv.org/abs/2505.05469)) ; à refaire sur nos briques |
| Écrasement d'une brique 2×2 : 4 226 N | essai publié, divisé par 4 pour nos briques imprimées (**choix prudent**) |
| Dedans : 12,5 kg/m² de poussée jusqu'à 4 m, 6,3 au-dessus, ou un choc de 1 kN à 1 m | règles techniques 2026 de Messe Frankfurt, § 4.1 |
| Dehors : 80 kg/m² | **forfait**, à remplacer par le vent du lieu |
| Jusqu'à 2 m : tenir penché de 10° | **choix**, inspiré des essais d'appareils |
| Collage : dix fois un emboîtement | **supposé**, à mesurer |
| Effort de côté d'un tenon : 10 N | **supposé** |
| Plancher d'un logement : 150 kg/m² | valeur courante |
| Impression : 10 g par heure | **supposé** ; le set 889, petit, a donné 4 g/h |

Le calcul par blocs a été comparé au calcul brique par brique sur huit consoles de 6 à 26 cm : il
donne un effort égal ou plus grand, sauf une fois, 9 % plus petit.

## Limites

- Un seul mât, vertical. Une forme à plusieurs pieds, une arche ou une forme trop fine pour un mât
  au-dessus de 2 m sera refusée ou mal servie.
- Les platines, soudures, boulons et le socle lui-même ne sont pas calculés.
- Le calcul porte sur l'ensemble terminé, pas sur le montage en cours. Posée seule, une section
  du dessous du feuillage peut se déboîter : la construire sur place, calée par-dessous, jusqu'à ce
  que ses voisines et les bras la tiennent. La page Modèle montre son contrôle, pièce par pièce.
- Séisme, neige, fatigue et température ne sont pas pris en compte.
- Aucun essai réel : ni briques, ni colle, ni armature n'ont encore été mis à l'épreuve.
