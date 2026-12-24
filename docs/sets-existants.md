# Sets existants (P3)

## Préparer (une seule fois)

```bash
uv run bf setup ldraw      # pièces LDraw
uv run bf setup catalog    # sets et inventaires Rebrickable
```

Relancer `bf setup catalog` de temps en temps pour connaître les nouveaux sets.

## Demander à Claude

- « Cherche un camion de pompiers de 100 à 400 pièces » → `set_search`
- « Importe le set 889 et montre-le-moi » → `set_import`, `preview_open`
- « Avec Brick Factory, fais la notice du set 889 » → `set_instructions` ([guide](notice.md))

Les noms de sets sont en anglais dans le catalogue. Sans Claude :

```bash
uv run bf set search "fire truck" --min-parts 100 --max-parts 400
uv run bf set import 889
uv run bf set import 76968 --file ~/Downloads/mon-modele.io   # fichier à soi (.io, .ldr, .mpd)
```

## Quand le set n'a pas de modèle 3D

La bibliothèque LDraw contient environ 1 500 sets (liste :
<https://library.ldraw.org/omr/sets>). Pour les autres, l'import crée une **planche de
pièces** : toutes les pièces de l'inventaire Rebrickable, posées à plat, une couleur par
étape. On peut donc voir et fabriquer les pièces, puis monter le set avec sa notice
d'origine, que Brick Factory [cherche et télécharge](notice.md). L'assemblage en 3D, lui, n'est pas reconstitué :
un inventaire ne dit pas où vont les pièces.

Pour avoir aussi le modèle assemblé, il faut un fichier fait par quelqu'un :

1. chercher le numéro du set avec « Studio » ou « .io », ou dans l'index
   [Official LEGO sets made in LDD](https://www.eurobricks.com/forum/forums/topic/41226-key-topic-official-lego-sets-made-in-ldd)
   (plus de 6 000 sets, jusqu'à 2021 environ) ;
2. un fichier `.io` s'importe tel quel ; un fichier `.lxf` s'ouvre d'abord dans
   BrickLink Studio, qui l'enregistre en `.io` ;
3. donner le fichier à Claude, ou à `bf set import <numéro> --file …`. Le modèle devient
   la version suivante du même projet, et son inventaire est contrôlé.

Une pièce que LDraw n'a pas encore (moule récent) n'est pas posée : elle est listée
dans « Manque ». Un décor imprimé absent est remplacé par la pièce unie. Bras, mains et
jambes prennent la couleur de la pièce principale. Relancer
`bf setup ldraw` de temps en temps ajoute les pièces nouvelles.

## Plusieurs modèles pour un set

Quand un set a plusieurs modèles dans l'OMR, l'import prend le principal ; `--model "Nom du modèle"` en choisit un autre, qui devient un
projet à part, sans contrôle d'inventaire.

## Une partie du set seulement

- « Importe le set 7140 et montre-moi ses parties » → `set_import`, `set_part`
- « Garde seulement le vaisseau, fais sa notice et ses plateaux » → `set_part`,
  `instructions_build`, `fabrication_plan`, `slice_plates`

La partie choisie devient un projet à part, avec sa notice et ses plateaux ; le projet du set
entier ne change pas. Sans Claude :

```bash
uv run bf set part 7140-1-x-wing-fighter            # liste les parties
uv run bf set part 7140-1-x-wing-fighter "Ship"     # par son nom ou son numéro
```

Les parties sont celles que l'auteur du modèle 3D a faites. Leurs noms sont souvent en
anglais, parfois sans signification (« subModel-3 ») : le nombre de pièces et les couleurs
aident à les reconnaître. Une planche de pièces, ou un modèle non divisé, n'en a pas : choisir
alors par couleur ou par étapes, avec `model_edit`. Les parties sont lues dans le modèle tel
qu'importé, sans les modifications faites ensuite.

## Lire le contrôle de l'inventaire

Le modèle est comparé à la liste officielle de Rebrickable, sans les pièces de rechange.

| Résultat | Sens |
|---|---|
| `exact` | mêmes pièces, mêmes numéros, mêmes couleurs |
| `equivalent` | tout y est, avec des rapprochements listés |
| `different` | il manque des pièces, il y en a en trop, ou des couleurs diffèrent |

Les rapprochements existent parce que LDraw et Rebrickable ne numérotent pas tout
pareil : autre numéro ou variante de moule, autre décor imprimé, ensemble (un torse
Rebrickable = torse, bras et mains LDraw), tuyau souple. Un « décor différent »
peut être le même dessin sous un autre numéro : à vérifier à l'œil si le dessin compte.

Un modèle `different` n'est pas forcément mal importé. Son auteur a pu oublier un
accessoire, ou employer les anciens gris. Les pièces sont posées telles que le fichier
les donne ; on peut ensuite demander à Claude de corriger, ce qui crée une nouvelle version.

Avec `REBRICKABLE_API_KEY` dans `.env`, les numéros LDraw des pièces restantes sont
aussi demandés à Rebrickable : le rapprochement est un peu plus complet.

## Limites

- Les autocollants ne sont pas dans les modèles LDraw : ils sont seulement comptés.
- Rien de tout cela ne va dans Git : les sets restent dans `projects/`, pour un usage
  strictement personnel.
