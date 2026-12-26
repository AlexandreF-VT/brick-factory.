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

La file **ne lance rien toute seule**, sauf le départ de nuit que tu as programmé (plus bas). Chaque plateau demande ta validation avec ton code, puis un
clic sur « Lancer l'impression » une fois l'imprimante vidée. Une impression ratée reste dans la
file, et demande une nouvelle validation.

Tant que la X2D n'est pas là, tout passe par l'imprimante simulée. La liaison avec la vraie
machine reste à écrire à son arrivée (phase H1).

Dans le Terminal : `uv run bf printer queue` montre la file, `uv run bf printer queue 889-1-radar-truck`
y ajoute un set.

### Moins de changements de bobine

Un plateau ajouté se range derrière ceux de sa couleur, même s'ils viennent d'un autre projet. Si
la file reste mélangée, un bouton la regroupe en commençant par la bobine en place, et dit combien
de changements tu évites. Les flèches gardent le dernier mot.

### Planning de nuit

Donne ton heure de coucher et de réveil. L'app garde pour chaque nuit le plus long plateau qui
finit avant ton réveil, et place les autres en journée. Il faut vider l'imprimante entre deux
plateaux : une nuit, un seul plateau.

Pour programmer le départ : valide ce plateau avec ton code, vide l'imprimante, mets la bobine,
puis « Programmer ce départ ». À l'heure dite, tous les contrôles d'un départ normal sont refaits.
Rien ne part si la validation a été retirée, refaite ou a expiré, si une autre impression est
passée entre-temps, ou si le Mac était en veille plus de 30 minutes après l'heure. Claude peut lire
ce planning, pas programmer un départ. L'app empêche la veille automatique du Mac, mais pas celle
qui suit la fermeture de l'écran : laisse-le ouvert et branché.

L'ABS chauffe des heures sans surveillance : garde un détecteur de fumée près de l'imprimante.

### Alertes sur l'iPhone

« Activer les alertes » crée un canal au nom tiré au hasard. Installe l'app gratuite
[ntfy](https://apps.apple.com/app/id1625396347), ajoute ce canal, puis envoie un essai. Tu reçois
un message à la fin d'un plateau, en cas d'échec, de pause ou de départ de nuit annulé.

Les messages passent par le serveur public ntfy.sh. Qui connaît le nom du canal peut les lire : ils
donnent le numéro du plateau et sa couleur, jamais le nom du projet. Rien n'est envoyé avant
l'activation. Le Mac doit rester allumé et ouvert ; sinon l'alerte arrive à son réveil.

### Coût

Coût = filament des plateaux + durée × puissance × prix du kWh, sans le port ni les ratés. Les
trois valeurs se changent en bas de la page.

| Valeur | Départ | Origine |
|---|---|---|
| Électricité | 0,2001 €/kWh TTC | Tarif Bleu, option Base, 6 kVA, 1er août 2026 |
| Puissance | 450 W | estimation : 250 W en PLA et 550 W en PC annoncés pour la X2D, rien en ABS |
| Filament | prix de l'ABS conseillé pour la couleur | liste d'achat |

### Noter une impression

Dans « Dernières impressions », donne une note de 1 à 5, les défauts vus et, si tu as essayé une
pièce avec une vraie LEGO, l'emboîtement. Les réglages suivants se corrigent seuls :

| Défaut | 1er cran | 2e cran |
|---|---|---|
| Pièce décollée, coins relevés | bordure de 5 mm | et plateau à 95 °C |
| Couches fendues | ventilation à 40 % | 20 % |
| Fils | buse à 265 °C | 260 °C |
| Pièces fragiles | 4 parois | 5 parois |
| Emboîtement | 0,01 mm par cran sur tenons, tubes, plots et nervures | jusqu'à 0,05 mm |

Un cran demande deux impressions avec le même défaut, ou une seule si elle a échoué (pour
l'emboîtement : un « trop » ou deux « un peu »). Une note ne compte que si le plateau employait
déjà les réglages actuels. Seules les vraies impressions comptent. Les corrections servent aux
plateaux préparés et découpés ensuite : un plateau validé ne change jamais. « Revenir aux réglages
de départ » les annule toutes, et une nouvelle calibration remet l'emboîtement à zéro.

Ces corrections viennent des usages courants de l'ABS, pas encore d'essais sur ta X2D.
