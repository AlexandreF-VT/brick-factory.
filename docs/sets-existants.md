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

Les noms de sets sont en anglais dans le catalogue. Sans Claude :

```bash
uv run bf set search "fire truck" --min-parts 100 --max-parts 400
uv run bf set import 889
uv run bf set import 889 --file ~/Downloads/mon-modele.mpd   # fichier à soi
```

Tous les sets n'ont pas de modèle LDraw : la liste est sur
<https://library.ldraw.org/omr/sets>. Quand un set y a plusieurs modèles, l'import
prend le principal ; `--model "Nom du modèle"` en choisit un autre, qui devient un
projet à part, sans contrôle d'inventaire.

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
- Un fichier Studio `.io` doit d'abord être exporté en LDraw.
- Rien de tout cela ne va dans Git : les sets restent dans `projects/`, pour un usage
  strictement personnel.
