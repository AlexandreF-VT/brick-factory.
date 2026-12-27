# Créer autrement : variantes, couleurs, stock, mouvement, mosaïque, minifig

Rien ici n'imprime. Chaque demande crée une nouvelle version du projet ; l'ancienne reste.
Une nouvelle version a besoin de sa propre notice et de ses propres plateaux.

## Dans l'app

Sur la page **Modèle**, « Faire évoluer ce modèle » propose :

- **Essayer d'autres couleurs** : huit palettes, ou une couleur à la fois. L'image change tout de
  suite ; « Garder ces couleurs » crée la version. Pièces et étapes ne bougent pas.
- **Comparer trois versions** : compacte, détaillée, économe en pièces, avec pièces, grammes,
  taille et fidélité à la forme. « Choisir celle-ci » en fait la dernière version.
- **Construire avec mes pièces** : le modèle est redessiné avec le stock seulement, plus petit
  s'il le faut. Les pièces des projets marqués « monté » sont mises de côté, sauf demande.
- **Le faire bouger** : roues, tourelle, couvercle ou hélice. Un curseur sous la 3D montre le
  mouvement.

Depuis l'**Accueil** :

- **Une mosaïque** : une photo devient un tableau de plots ronds, de 13 à 51 cm. La photo est
  lue sur le Mac, n'est envoyée nulle part et n'est pas gardée.
- **Une minifig** : coiffure, visage, tenue, texte, accessoire, visibles en 3D à chaque choix.

## Dans une conversation avec Claude

`model_variants`, `model_recolor`, `model_from_stock`, `model_animate`, `model_progress`,
`mosaic_create`, `minifig_create`.

## Mécanismes

| Mécanisme | Construction |
|---|---|
| Roues | deux essieux Technic dans des briques percées |
| Tourelle | plateau tournant 2×2 (3680 et 3679) entre le haut et le bas |
| Couvercle | charnières 1×2 (3937 et 3938) à l'arrière, ouverture d'environ 100° |
| Hélice | deux pales croisées sur un axe, à l'avant, avec ou sans place pour un moteur |

Le moteur n'est pas imprimé : la liste de ce qu'il faut acheter accompagne la version.

## Buse de 0,2 mm

Les plateaux d'une minifig prennent d'office la buse de 0,2 mm et une couche de 0,08 mm. Il faut
monter cette buse avant d'imprimer. Pour un autre modèle : `fabrication_plan(nozzle=0.2)`.

## Limites

- « Trois versions », « avec mes pièces » et « faire bouger » demandent une forme d'origine :
  pas un set importé, ni un modèle posé brique par brique.
- Mécanismes, brique ronde percée en croix et relief de 0,4 mm n'ont pas été essayés en vrai.
  Le jeu des pièces mobiles se règlera avec une première impression.
- Les roues demandent un modèle de 14 tenons de large au plus.
- Un plateau n'a qu'une couleur : visage et motif sortent en relief, à peindre au feutre fin.
- Une grande mosaïque a beaucoup de pièces : 1 039 pour 26 × 26 cm, 2 337 pour 38 × 38 cm.
