# Formes en briques (P4)

Brick Factory transforme une forme 3D en modèle en briques, puis vérifie que le modèle
s'emboîte et tient debout. Rien n'est imprimé.

## Demander à Claude

- « Transforme l'exemple maison en briques. »
- « Transforme ~/Downloads/objet.stl en briques, 30 tenons de long, en rouge. »
- « Refais-la en plus petit, avec un dessus lisse. »
- « Est-ce que ça tient ? Montre-moi les défauts. »
- « Remplace le rouge par du gris foncé. »

Ou dans le Terminal :

```bash
uv run bf model generate maison --example maison
uv run bf model generate objet --file ~/Downloads/objet.stl --size 30 --color rouge
uv run bf model check objet
```

Exemples fournis : maison, voiture, arbre, boule, pyramide, tour, anneau, pont, table,
champignon. Formats lus : STL, OBJ, PLY, GLB, glTF, OFF et 3MF. Un STL n'a pas de couleur :
en choisir une.

## Réglages

| Réglage | Effet |
|---|---|
| `size` | plus grande dimension en tenons, de 4 à 100 (24 tenons = 19 cm) |
| `color`, `colors`, `max_colors` | une seule teinte, teintes permises, nombre maximal (6) |
| `slopes` | pentes là où elles suivent mieux la forme (oui par défaut) |
| `finish` | `studs` (tenons apparents) ou `smooth` (tuiles, plus de pièces) |
| `hollow` | intérieur creux : moins de plastique (oui par défaut) |
| `up` | axe vertical du fichier (`y` ou `z`) si le modèle sort couché |

La **fidélité** compare le volume des briques à celui de la forme (1 = identique). Un détail
plus petit qu'un tenon disparaît : augmenter `size` pour le garder. Compter quelques
secondes, plus pour un grand modèle plein de courbes.

## Ce qui est contrôlé

| Contrôle | Défaut signalé |
|---|---|
| Emboîtement | pièce ou groupe de pièces relié à rien |
| Collisions | deux pièces dans le même espace |
| Liaisons | grande pièce tenue par un seul tenon |
| Stabilité | tenon trop chargé (le modèle se déboîte), ou modèle qui bascule |

La stabilité calcule l'effort du **tenon le plus chargé** : à 100 %, il lâche. Elle suppose
qu'un tenon retient 0,98 N (100 g), valeur mesurée sur de vraies LEGO et publiée avec
[BrickGPT](https://arxiv.org/html/2505.05469v3). Nos pièces en ABS auront leur propre
valeur, mesurée après la calibration (H2) : d'ici là, ce chiffre est une estimation.

Dans la visionneuse, « Contrôle du montage » donne le bilan et peut montrer les pièces en
cause en rouge, les autres devenant transparentes.

## Limites

- Les pièces d'un set qui sortent du catalogue sont mesurées sur leur dessin LDraw, par
  pas de 0,8 mm. Leurs défauts sont marqués « à vérifier » : tuyaux souples, clips et
  minifigs peuvent être signalés à tort.
- Une planche de pièces (set sans modèle 3D) n'est pas un montage : elle n'est pas contrôlée.
- Les étapes suivent les niveaux, de bas en haut. Le vrai ordre de montage viendra en P5.
