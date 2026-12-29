# Se servir de l'app sans commande (P9)

Ouvrir « Brick Factory » (Cmd+Espace), ou l'adresse http://127.0.0.1:8765 après `uv run bf serve api`. Les pages :

## Visite guidée et affichage

À la première ouverture, une visite en huit étapes montre l'accueil et chaque page. « Suivant » ou
les flèches du clavier l'avancent, « Passer la visite » ou Échap la ferment pour de bon.

Le bouton « Aa », en haut à droite, règle :

| Réglage | Choix |
|---|---|
| Couleurs | comme le Mac, clair ou sombre, y compris la vue 3D |
| Taille du texte | normal (16), grand (18), très grand (21) |
| Visite guidée | la revoir |

Les réglages sont gardés par la fenêtre où on les fait : l'app et un navigateur ont chacun les
leurs. La notice en PDF et les photos des sets restent sur fond blanc.

## Accueil : un nouveau projet

| Départ | Ce que tu donnes | Ce que l'app fait | Où elle t'attend |
|---|---|---|---|
| Un set LEGO | son numéro, ou son nom choisi dans la liste | import, contrôle avec l'inventaire de la boîte | nulle part |
| Un objet en photo | une ou plusieurs photos, une taille | objet 3D par un service gratuit, puis briques | devant l'objet, puis devant le modèle |
| Une idée | une description | un texte à coller dans Claude, qui pose ses questions et dessine la forme, puis briques | devant la forme lisse, puis devant le modèle |
| Un fichier 3D | GLB, STL, OBJ, PLY, 3MF, et une taille | briques | devant le modèle |

Ensuite, dans tous les cas : notice, plateaux par couleur, découpe par Bambu Studio. Tu peux
fermer l'app pendant ce temps, le travail continue. Il ne reste alors qu'à valider chaque
plateau, avec ton code. **L'app ne valide et n'imprime jamais rien à ta place.**

Devant un modèle, tu peux continuer, changer la taille, ou le redresser s'il est couché.
Chaque essai est une nouvelle version : l'ancienne reste dans « Modèle ».

Pourquoi passer par Claude pour une idée ? Transformer une phrase en formes demande une
intelligence artificielle. L'app prépare la demande et reprend la main dès que la forme est là.

Un échec s'explique sur la page, avec un bouton « Réessayer » qui repart de l'étape ratée.

## Formes 3D : imprimer sans briques

Le même départ, une idée ou un fichier 3D, mais l'objet s'imprime d'un seul bloc et d'une seule
couleur. Les formes sont rangées sur cette page, pas dans « Mes projets ».
Guide : [formes-3d.md](formes-3d.md).

## Sets LEGO : tous les sets existants

Tous les sets du catalogue Rebrickable (environ 29 000 fiches), avec la photo de chacun. Un clic
sur la photo l'agrandit ; les flèches du clavier passent au set suivant. Recherche par numéro ou
nom anglais, filtres par thème, années et notice. Les livres et objets dérivés sont masqués tant
que leur case n'est pas cochée.

En tête du filtre « Thème », « Cadeaux aux employés LEGO » réunit les 19 cadeaux de Noël offerts chaque
année aux employés, de 2008 à 2026, que Rebrickable mélange avec d'autres sets. La recherche
« cadeau employés » les trouve aussi. La liste est dans `sources/employee_gifts.py`, à compléter
chaque année.

| Notice | Sens |
|---|---|
| Sur ce Mac | le PDF est déjà téléchargé |
| Un site | lien vers la page de LEGO ou d'Internet Archive, téléchargement en un clic |
| À créer depuis un modèle 3D | pas de scan, mais Brick Factory sait calculer la notice |
| À vérifier | ce numéro a servi à plusieurs sets : regarder si c'est le bon |
| Pas encore cherchée | son tour viendra ; « Chercher » le fait passer devant |
| Rien trouvé | en attente 3 jours, puis recherche approfondie, sans rien faire |
| Introuvable automatiquement | à confier à Claude (« Demander à Claude »), réessayé tous les 30 jours |

La recherche tourne à part, un set toutes les quelques secondes pour ne pas gêner les sites. Le
premier passage prend une dizaine d'heures en tout, en plusieurs fois s'il le faut ; il se met
en pause d'un clic. Un site en panne ne compte pas comme une notice absente. Le catalogue est
retéléchargé chaque semaine. Même chose dans le Terminal : `uv run bf set links`.

Environ 1 050 fiches n'ont pas de photo chez Rebrickable. L'app la cherche alors chez BrickLink
puis Brickset, sous le numéro exact du set (environ 600 trouvées). Une trentaine d'objets y sont
rangés sous un autre numéro : ils ont été reconnus un par un. Sinon, elle compose une planche avec les
photos des boîtes, figurines et pièces du set, marquée « Contenu du set » (environ 120 fiches). Pour
les autres, ouvrir la fiche et cliquer sur « Demander à Claude » : il cherche sur le web et ajoute la
photo.

Claude voit les sets qui restent avec `set_library`, cherche sur le web, puis range le PDF ou
garde le lien de la page.

## Mes projets

Une carte par projet, avec sa dernière version et ce qui reste à faire :

| État | Sens |
|---|---|
| Vide | pas encore de modèle |
| À préparer | il manque les plateaux |
| À découper | plateaux faits, pas encore découpés par Bambu Studio |
| À valider | plateaux découpés, à regarder et à valider |
| Prêt à imprimer | un plateau est validé |
| Impression commencée | une partie des plateaux est imprimée |
| Imprimé | tous les plateaux sont faits |
| Monté | tu l'as indiqué toi-même |

« Notice » ouvre le PDF, celui de Brick Factory ou celui d'origine.

« Étiqueter » range un projet avec tes propres mots (« cadeau », « véhicules »…). Un clic sur une
étiquette, en haut de la page, ne montre que ses projets. La recherche regarde le nom et les
étiquettes, sans tenir compte des accents ; plusieurs mots se combinent.

### Vitrine : montrer une création, l'envoyer ailleurs

« Vitrine » ouvre la fiche d'un projet : une grande image, ses chiffres et un résumé que tu écris,
ou que Claude écrit si tu le lui demandes. « Enregistrer l'image » en fait un PNG à partager.

| Export | Ce que c'est | Où l'ouvrir |
|---|---|---|
| BrickLink Studio | le modèle complet, au format LDraw | Studio : File, puis Import |
| Rebrickable | la liste de pièces, avec ses numéros | sur une de tes listes : Import/Delete Parts |
| BrickLink | une liste de recherche, pour le prix des vraies pièces | Wanted List, Upload, BrickLink XML |

La fiche signale les pièces et les couleurs sans équivalent sûr. Le numéro d'une pièce est vérifié
dans le catalogue Rebrickable s'il est téléchargé ; BrickLink n'a pas de catalogue libre, et peut
en refuser quelques-unes. Le fichier arrive dans « Téléchargements », par le navigateur.

### Statistiques

Pièces imprimées, filament, heures, par mois, par projet et par couleur. Les impressions simulées
sont comptées à part. Les durées sont celles prévues par Bambu Studio ; une impression arrêtée
compte pour la part faite.

La petite poubelle, sur l'image, supprime le projet. Il part à la corbeille, en bas de la page,
et « Annuler » le ramène aussitôt. Ses validations sont retirées : rétabli, il faut valider de
nouveau ses plateaux. Rien n'est effacé tout seul ; « Effacer » et « Vider la corbeille » le font
pour de bon, après une question. Un projet en préparation, en cours d'impression, ou dont les
réglages de calibration sont en service ne peut pas être supprimé.

## Modèle

La même vue 3D qu'avant. « Monter en 3D » montre une étape à la fois, en grand : les
pièces à prendre dans leur cadre, le numéro de l'étape, les pièces nouvelles en orange. Les
flèches du clavier tournent les pages. Les plateaux se parcourent de la même façon.

Au clavier : ← et → changent d'étape ou de plateau, Échap revient au modèle.

## Dépannage

L'app contrôle l'installation et dit, pour chaque problème, ce qu'il empêche et quoi faire.
Quatre réparations se lancent d'un clic : bibliothèque de pièces, catalogue des sets,
sauvegarde, branchement de Claude. Elles ajoutent ou téléchargent, et n'effacent rien. Pour le
reste, la page donne la ligne à coller dans le Terminal ou l'adresse à ouvrir. En dernier
recours, elle prépare un diagnostic à coller dans Claude.

Dans le Terminal, la même chose : `uv run bf doctor`.

## Limites

- Le service photo gratuit limite le nombre d'essais par jour, et peut être en panne.
- Un set sans modèle 3D publié donne ses pièces à plat et la notice d'origine.
- La vignette d'un projet se dessine à la première ouverture : quelques secondes pour un grand
  modèle.
