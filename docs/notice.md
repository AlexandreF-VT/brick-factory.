# Notice de montage

Brick Factory produit la notice d'un projet en briques, inventé ou importé d'un set : un PDF
en paysage, et les mêmes étapes à feuilleter en 3D dans la visionneuse.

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
- des lots numérotés si le modèle est grand ;
- la liste de toutes les pièces et le modèle terminé.

Les axes et poutres Technic montrent leur longueur à l'échelle 1:1 : imprime le PDF à
100 %, sans « ajuster à la page ».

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
  elles vont. Claude donne le lien de la notice officielle. Avec un fichier `.io`, `.ldr` ou
  `.mpd` du set, la notice se fait normalement ([où en trouver](sets-existants.md)).
- Le fichier LDraw est relu par nos tests, mais n'a pas encore été essayé dans LPub3D.
