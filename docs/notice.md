# Notice de montage

Brick Factory produit la notice d'un projet en briques, inventé ou importé d'un set : un PDF
en paysage, et les mêmes étapes animées en 3D, sur le Mac, l'iPhone ou l'iPad.

## Avec Claude

- « Avec Brick Factory, fais la notice du set 889 » (importe le set si besoin)
- « Fais la notice de la petite maison »
- « Fais la notice du set 889 au format A5, avec 4 pièces par étape au plus »
- « Montre-moi l'étape 12 en 3D »
- « L'étape 12 est confuse, coupe-la en deux »
- « Tourne la vue à l'étape A3, on ne voit pas la pièce »

Compte quelques secondes pour un petit modèle, et une à trois minutes pour plusieurs
centaines de pièces. Claude donne l'avancement et te prévient des étapes à regarder.

### Si Claude cherche la notice sur le web

C'est qu'il n'a pas Brick Factory sous la main, ou ne pense pas à s'en servir. Dans l'ordre :

1. Ouvre une conversation ordinaire dans l'app Claude du Mac. Les outils du Mac n'existent ni
   sur le site, ni sur le téléphone, ni dans le chat d'un projet en ligne.
2. Demande « Quel est l'état de Brick Factory ? ». S'il ne trouve pas l'outil, lance
   `uv run bf connect` dans le dossier du dépôt : la commande vérifie que le serveur démarre.
   Quitte ensuite Claude avec Cmd+Q et rouvre-le.
3. Nomme l'outil dans ta demande : « Avec Brick Factory, … ».

La commande `uv run bf notice 889 --open` donne le même PDF sans passer par Claude.

## Quand le set n'a pas de modèle 3D

La recherche continue toute seule, dans cet ordre, jusqu'à trouver :

1. le site de LEGO : la plupart des sets depuis la fin des années 1990 ;
2. Internet Archive : livrets numérisés, y compris pour des sets des années 1970 et 1980 ;
3. le web : Claude visite les sites de collectionneurs, essaie l'autre numéro du set (le 497
   européen est le 928, par exemple) et cherche un modèle 3D. Il rend à Brick Factory les
   adresses trouvées, qui deviennent un PDF, même si le site ne donne que des images de pages.
   Un modèle 3D trouvé donne une notice calculée.

La notice d'origine est gardée dans `projects/_notices/<numéro>/`, avec sa source. Sans Claude,
seules les étapes 1 et 2 se font : `uv run bf notice 8860 --open`. Pour une adresse trouvée à
la main : `uv run bf set manual 8860 --url https://… --open`.

Un site peut refuser le téléchargement, ou demander un compte ou un paiement : Claude donne
alors la page sans forcer. Quelques sets n'ont de notice nulle part.

## Sans Claude

```bash
uv run bf notice 889 --open                       # set importé au besoin, PDF ouvert à la fin
uv run bf notice petite-maison                    # A4 paysage, 6 pièces par étape au plus
uv run bf notice petite-maison --format A5        # ou screen, pour un écran 16:9
uv run bf notice petite-maison --max-pieces 4     # redécoupe en étapes plus petites
uv run bf notice petite-maison --restart          # oublie les retouches
```

Il faut la bibliothèque LDraw (`uv run bf setup ldraw`).

## Ce que contient la notice

- une couverture : image, nom, nombre de pièces, âge indicatif (déduit du nombre de pièces) ;
- les étapes : pièces à prendre en haut à gauche, pièces nouvelles entourées, flèche quand
  la pose n'est pas évidente, symbole quand il faut tourner le modèle ;
- les sous-ensembles, sur fond de couleur, avec une lettre et leurs propres numéros (A1, A2…),
  puis l'étape qui les pose ;
- des sachets numérotés à partir de 120 pièces, d'environ 80 pièces chacun. Chaque sachet
  commence par la liste de ses pièces, et a l'échelle qui les montre le mieux ;
- la liste de toutes les pièces et le modèle terminé.

Les axes et poutres Technic montrent leur longueur à l'échelle 1:1 : imprime le PDF à
100 %, sans « ajuster à la page ».

## Notice animée en 3D

Page Modèle, « Monter en 3D ». À chaque « Suivante », la vue tourne si besoin, puis les pièces
arrivent une à une, du côté d'où il faut les poser. Un sous-ensemble arrive d'un bloc.

- « Lecture » enchaîne les étapes toutes seules, « Pause » s'arrête sur l'étape à l'écran.
- « Revoir l'étape » rejoue l'étape.
- On peut tourner et agrandir le modèle à tout moment.
- Si le Mac ou l'iPhone est réglé sur « Réduire les animations », les étapes changent sans
  mouvement ; « Lecture » et « Revoir » restent animés.

## Pièces par sachet

Sous « Pièces par sachet », chaque sachet montre ses pièces en image. Touche une pièce quand elle
est dans son sachet : elle s'efface, et le compte de ce qui reste diminue. Les coches restent sur
l'appareil où elles sont faites. Une notice faite avant la version 1.15 n'a qu'un sachet à
l'écran : la refaire (`uv run bf notice <projet>`) pour les avoir tous.

## Sur l'iPhone ou l'iPad

1. Sur le Mac : page Modèle, « Suivre sur iPhone ou iPad ».
2. Vise le QR code avec l'appareil photo de l'iPhone ou de l'iPad, relié au même Wi-Fi.

Toute la notice est chargée d'un coup : le Mac peut ensuite se mettre en veille, tant que la page
reste ouverte. Elle reprend à l'étape où tu t'étais arrêté. Le lien marche douze heures, ou
jusqu'à « Fermer le lien » ; un nouveau partage ferme le précédent.

Si la page ne s'ouvre pas :

- le Mac peut demander si Python peut accepter des connexions : réponds « Autoriser » ;
- un VPN sur le Mac ou sur le téléphone empêche souvent la liaison : coupe-le ;
- le Wi-Fi « invité » d'une box isole les appareils : prends le Wi-Fi principal.

Pour que l'écran ne s'éteigne pas pendant le montage : Réglages, Luminosité et affichage,
Verrouillage automatique.

Le lien n'ouvre que cette notice, en lecture seule : ni les autres projets, ni les validations,
ni l'imprimante. Il est tiré au hasard et n'existe que sur le réseau de la maison. Port 8766,
modifiable avec `BRICK_FACTORY_SHARE_PORT` dans `.env`.

## Fichiers

Tout est dans `projects/<projet>/notices/vNNN/`, à côté des versions. Refaire une notice ne
change donc pas la version, ni sa validation.

| Fichier | Contenu |
|---|---|
| `<projet>-vNNN-notice.pdf` | la notice |
| `<projet>-vNNN-notice.mpd` | les mêmes étapes au format LDraw, pour LPub3D, LeoCAD ou Studio |
| `plan.json` | le découpage et tes retouches |

Une notice de set LEGO reste pour ton usage personnel : ce dossier n'est jamais envoyé sur Git.

## Comment c'est calculé

1. **Ordre.** Le modèle terminé est démonté par la pensée, pièce par pièce, en ne retirant que
   ce qui peut sortir ; lu à l'envers, c'est l'ordre de montage. Pour un set importé, les
   étapes et sous-modèles de l'auteur du fichier sont suivis tant qu'ils sont possibles.
2. **Découpage.** Des étapes de quelques pièces, toutes du même côté et à la même hauteur.
3. **Vues.** La vue ne change que si une pièce nouvelle serait cachée.
4. **Rejeu.** La notice est rejouée : chaque pièce est posée une seule fois, tient à ce qui
   existe, arrive par un chemin libre, et se voit.

## Limites

- « Pose impossible » ou « pièce reliée à rien », sur un set importé : le fichier d'origine
  suit un ordre que le calcul n'a pas su rendre montable, souvent sur un grand modèle monté
  de côté. Regarde ces étapes en premier.
- « Pose à vérifier » vise une pièce mesurée sur son dessin LDraw (clip, roue, bras de
  figurine) : le calcul la croit gênée, souvent à tort.
- « Pièce peu visible » vise une pièce cachée sous tous les angles essayés, comme un renfort
  au cœur du modèle. Couper ou tourner l'étape aide souvent.
- Un set sans modèle 3D publié n'a pas de notice calculée : sa liste de pièces ne dit pas où
  elles vont. C'est alors sa notice d'origine qui est cherchée (voir plus haut).
- Le fichier LDraw est relu par nos tests, mais n'a pas encore été essayé dans LPub3D.
