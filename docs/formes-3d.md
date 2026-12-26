# D'une idée à un objet : la forme 3D lisse

Une forme lisse est l'objet lui-même, sans briques. Elle sert à deux choses : l'imprimer telle
quelle, d'un seul bloc, ou la vérifier avant de la passer en briques.

## Dans l'app : l'onglet « Formes 3D »

1. « Une idée » : écrire la description, puis coller dans Claude la demande préparée.
2. Claude pose ses questions (usage, dimensions, proportions, couleurs, détails), résume ce qu'il
   a compris, attend ton accord, puis dessine.
3. L'app montre la forme sous quatre angles et attend. Choisir la taille, la couleur et la
   finesse, ou demander une retouche à Claude : chaque retouche est une nouvelle version.
4. L'app pose la forme sur le plateau et Bambu Studio la découpe. Rien ne s'imprime sans la
   validation du plateau, avec ton code.

« Un fichier 3D » suit le même chemin avec un GLB, STL, OBJ, PLY ou 3MF.

Depuis l'accueil, « Une idée » commence de la même façon, puis continue en briques. Sur la page
d'une forme, « Préparer l'impression » et « Passer en briques » restent possibles plus tard.

## Dans une conversation avec Claude

Décrire l'idée suffit. Outils utilisés : `shape_build` (forme lisse), `preview_open`, puis
`fabrication_plan` pour l'imprimer ou `model_generate(shape=…)` pour les briques.

Claude dessine avec des volumes simples (boîte, cylindre, ellipsoïde, cône, toit…), qui peuvent
être inclinés (`tilt`) ou creuser les précédents (`cut`).

## Réglages

| Réglage | Valeur de départ |
|---|---|
| Couche | 0,20 mm (0,12 mm au choix, plus fin et plus lent) |
| Remplissage | 15 % |
| Couleur | une seule pour toute la forme |
| Supports | ajoutés si la forme a des surplombs |

## Limites

- Une seule couleur à l'impression, même si l'aperçu en montre plusieurs.
- Un objet plus grand que le plateau est refusé : il n'est pas coupé en morceaux.
- Les volumes simples conviennent aux objets géométriques, pas à un visage ou un animal réaliste.
  Pour ceux-là, partir d'un scan ou d'un fichier 3D.
- Un scan ouvert ou en plusieurs morceaux donne un avertissement ; il n'est pas réparé.
- La solidité n'est pas calculée : une paroi trop fine est seulement signalée.
