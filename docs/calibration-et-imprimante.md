# Calibration assistée et suivi de l'imprimante (P10)

Deux pages de l'app : « Calibration » et « Imprimante ». Claude sait faire la même chose.

## Régler l'emboîtement

1. Page **Calibration** : choisis M1 et la couleur de ton ABS, puis « Préparer la plaque ». Elle
   se construit et se découpe toute seule, en quelques minutes.
2. Valide son plateau avec ton code et imprime-le, comme n'importe quel plateau.
3. Une fois les pièces froides, essaie chaque éprouvette avec une vraie LEGO. Son code est gravé
   dessus : retrouve-le à l'écran et choisis entre « trop lâche » et « trop serré ».
4. Les réglages se calculent au fur et à mesure. « Utiliser ces réglages » les met en service :
   toutes les nouvelles pièces les emploient. Ensuite, changer une note les corrige aussitôt.
5. L'app propose la plaque suivante.

| Plaque | Ce qu'elle règle |
|---|---|
| M1 | tenons, tubes, plots, nervures. À faire en premier, puis en série fine |
| M4 | rien : vingt pièces identiques, pour vérifier que le résultat se répète |
| M2 | Technic : trous, axes, trous en croix, pins |
| M3 | barres, clips, et retrait de l'ABS (mesuré au pied à coulisse sur les plaques L) |

Avec Claude : « Prépare une plaque M1 en rouge », puis « S1 à S3 trop lâches, S5 parfait, S8 trop
serré ». Dans le Terminal : `cd ~/brick-factory && uv run bf calibration start M1 --color rouge`.

### Comment le réglage est calculé

Dans une série, chaque éprouvette serre un peu plus que la précédente. Le réglage retenu est le
milieu de la zone « parfait », ou le passage entre « lâche » et « serré ». Il faut au moins trois
notes. Une note seule contre toutes les autres est écartée et signalée : réessaie cette pièce. Si
toute la série est trop lâche ou trop serrée, la plaque suivante part de la dernière valeur.

### À savoir

- Chaque couleur d'ABS a son profil. Un seul est en service à la fois ; les plateaux d'une autre
  couleur portent un avertissement.
- Des éprouvettes « imprimées » par l'imprimante simulée n'existent pas : l'app demande de
  confirmer qu'elles sont réelles avant de changer tes réglages.
- Les plateaux déjà préparés gardent leurs anciens réglages. L'app te signale ceux à refaire.
- Seules les éprouvettes tenons en haut sont imprimées, comme toutes nos pièces.

## Suivre l'imprimante

La page **Imprimante** montre l'impression en cours, puis :

- **la file** : ajoute tous les plateaux restants d'un set, change leur ordre, ou regroupe-les par
  couleur pour changer moins souvent de bobine ;
- **pour finir tes sets** : plateaux restants, durée et ABS nécessaires ;
- **les bobines** : grammes par couleur, et ce qui manque pour la file.

La file **ne lance rien toute seule**. Chaque plateau demande ta validation avec ton code, puis un
clic sur « Lancer l'impression » une fois l'imprimante vidée. Une impression ratée reste dans la
file, et demande une nouvelle validation.

Tant que la X2D n'est pas là, tout passe par l'imprimante simulée. La liaison avec la vraie
machine reste à écrire à son arrivée (phase H1).

Dans le Terminal : `uv run bf printer queue` montre la file, `uv run bf printer queue 889-1-radar-truck`
y ajoute un set.
