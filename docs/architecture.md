# Architecture

```
 Alexandre  <──conversation──>  Claude (Desktop / Code)
                                    │ outils MCP (stdio)
                                    ▼
                    brick_factory.mcp_server   ← résumés courts
                                    │ API Python interne
   parts · geometry · sources · engine · checks · instructions · fabrication · printer · calibration
                                    │
                    brick_factory.api (FastAPI, 127.0.0.1:8765)
                                    │
                    viewer/ (three.js) : 3D, notice, bouton « Valider »
```

Tout tourne sur le Mac : les calculs lourds ne consomment pas de tokens.

## Principes

1. **Deux niveaux de géométrie** : nominale (`parts/nominal.py`, cotes LEGO
   théoriques) et fabrication (`geometry/`, corrigée pour X2D + ABS + profil).
2. **LDraw comme format pivot** entre les sources, le moteur, la notice et la visionneuse.
3. **Reprise de l'open source derrière de petites interfaces** (`THIRD_PARTY.md`) :
   bibliothèques Python importées, gros programmes appelés en ligne de commande.
4. **Garde-fou d'impression** : une validation signée avec le code d'Alexandre
   (`project/signing.py`), liée à l'empreinte du plateau découpé, à l'imprimante, à une
   seule impression et à 24 h. L'imprimante (`printer/`) la contrôle elle-même.
5. **Imprimante derrière des adaptateurs** : `simulated` maintenant, LAN X2D
   (MQTT 8883 + FTPS 990, mode développeur) en H1, Bambu Connect en repli.

## Ce que contient P0

| Élément | Fichier |
|---|---|
| Réglages (env, `.env`, chemins, programmes externes) | `config.py` |
| Diagnostic de l'installation | `doctor.py`, `bf doctor`, outil MCP `system_status` |
| Cotes nominales du système | `parts/nominal.py` |
| Profils X2D et ABS de départ | `profiles/`, `fabrication/profiles.py` |
| Téléchargement de la bibliothèque LDraw | `sources/setup.py`, `bf setup ldraw` |
| Empreintes de fichiers (base du jeton) | `project/hashing.py` |
| Interface imprimante + imprimante simulée | `printer/` |
| API locale + visionneuse | `api/app.py`, `viewer/` |
| Serveur MCP (3 outils en lecture seule) | `mcp_server/server.py` |

## Ce qu'ajoute P2

| Élément | Fichier |
|---|---|
| Projets, versions, validations, vue courante (SQLite) | `project/store.py` |
| Modèle en briques et export LDraw | `project/model.py` |
| Position d'une pièce sur la grille → repère LDraw | `parts/placement.py` |
| Couleurs (noms français, codes LDraw) | `parts/colors.py` |
| Fichier LDraw autonome pour la visionneuse | `sources/ldraw_pack.py` |
| Démarrage de la visionneuse à la demande | `api/launcher.py` |
| Branchement de Claude Desktop | `mcp_server/connect.py`, `bf connect` |

Le serveur MCP et l'API sont **deux programmes** : Claude écrit la vue voulue dans
la base, l'API la pousse à la page (`/api/events`). L'API reste ouverte quand
Claude redémarre ; elle est remplacée quand le **numéro de version** du paquet change.

Une version est un dossier `projects/<projet>/versions/vNNN/` qu'on ne modifie
jamais. Sa validation est liée à l'empreinte des fichiers, dure 24 h et ne vaut
que pour son usage. Celles des impressions sont à part (voir P6).

La validation d'un modèle n'est qu'un accord noté : un programme lancé sur le Mac avec
tes droits pourrait appeler la route locale. Elle ne permet donc pas d'imprimer.

## Ce qu'ajoute P3

| Élément | Fichier |
|---|---|
| Import d'un set, de bout en bout | `sources/set_import.py`, `bf set import` |
| Parties d'un set (vaisseau, figurine…), projet à part | `sources/set_sections.py`, `bf set part` |
| Téléchargement des modèles de l'OMR, gardés dans le cache | `sources/omr.py` |
| Lecture d'un modèle LDraw complet (`.ldr`, `.mpd`) | `sources/ldraw_model.py`, `sources/ldraw_text.py` |
| Lecture des fichiers BrickLink Studio (`.io`) | `sources/studio.py` |
| Planche de pièces d'un set sans modèle 3D | `sources/set_parts.py` |
| Catalogue Rebrickable : sets, inventaires, couleurs | `sources/rebrickable_catalog.py`, `bf setup catalog` |
| Comparaison du modèle et de l'inventaire officiel | `sources/inventory.py` |

Une pièce importée qui tombe sur la grille devient une brique ordinaire (`x`, `y`,
`z`, `rot`). Les autres gardent leur matrice LDraw exacte dans `transform`. Le
dossier de version contient en plus `source.mpd` (le fichier d'origine) et
`inventory.json` (le contrôle).

## Ce qu'ajoute P4

| Élément | Fichier |
|---|---|
| Volume, tenons et logements d'une pièce | `checks/shapes.py`, `geometry/voxels.py` |
| Liaisons, collisions, pièces flottantes | `checks/assembly.py` |
| Équilibre du modèle sous son poids (HiGHS, par SciPy) | `checks/stability.py` |
| Bilan en clair, gardé en mémoire par empreinte | `checks/report.py`, `bf model check` |
| Maillage → grille (1 tenon × 1 plaque) et teintes | `engine/form.py` |
| Pose des pièces, pentes, réparations | `engine/layout.py` |
| Essais, choix du meilleur, enregistrement | `engine/generate.py`, `bf model generate` |
| Dix formes d'exemple | `engine/samples.py` |
| Modifications ciblées | `project/edit.py` |

Les volumes des pièces du catalogue sont calculés ; ceux des autres pièces sont mesurés
sur leur dessin LDraw, par pas de 0,8 mm. Un défaut trouvé sur une pièce mesurée est donc
signalé « à vérifier », jamais comme une erreur certaine.

Le moteur contrôle lui-même la stabilité avant de rendre un modèle : si la version creuse
est trop fragile, il essaie une autre pose, puis un intérieur plein.

## Ce qu'ajoute P5

| Élément | Fichier |
|---|---|
| Ordre de montage (démonter, puis lire à l'envers) | `instructions/sequence.py` |
| Sous-ensembles et étapes d'un fichier importé | `instructions/structure.py` |
| Découpage, vues, retouches, rejeu | `instructions/plan.py` |
| Dessin des pièces, sans carte graphique (NumPy) | `instructions/render.py`, `instructions/meshes.py` |
| Mise en page du PDF (ReportLab) | `instructions/layout.py` |
| Notice d'origine : LEGO, Internet Archive, adresses trouvées par Claude | `sources/manuals.py`, `bf set manual` |
| Fichier LDraw à étapes (STEP, ROTSTEP, méta LPub) | `instructions/export.py` |
| Fichiers, travail en arrière-plan, étapes pour la visionneuse | `instructions/build.py`, `bf notice` |

Le plan prévoyait LPub3D, LeoCAD ou Blender pour les images. Le dessin est finalement écrit
par nous : rien à installer ni à ouvrir, la même image partout, et chaque pièce nouvelle peut
être entourée ou écartée. Le fichier LDraw à étapes permet de reprendre la mise en page
dans LPub3D.

Une notice vit dans `projects/<projet>/notices/vNNN/`, hors de la version : la refaire ne
change pas l'empreinte, ni la validation. Le serveur MCP la calcule dans un programme à part
(`bf notice`), qui note son avancement dans `progress.json`.

## Ce qu'ajoute P6

| Élément | Fichier |
|---|---|
| Sens d'impression et besoin de supports | `fabrication/orientation.py` |
| Maillages imprimables, gardés en cache | `fabrication/meshes.py` |
| Répartition par couleur, rechanges, stock | `fabrication/planning.py` |
| Plateau 3MF, écrit et relu | `fabrication/plate_file.py` |
| Profils de Bambu Studio mis à plat, plus nos réglages | `fabrication/presets.py`, `profiles/` |
| Découpe et lecture du rapport | `fabrication/slicing.py` |
| Fichiers, travail en arrière-plan, résumés | `fabrication/build.py`, `bf plates` |
| Clé des validations, enfermée par le code | `project/signing.py` |
| Validations, envois, historique, stock | `project/prints.py`, `bf printer` |
| Interface commune, imprimante simulée, place de la X2D | `printer/` |

Un plan vit dans `projects/<projet>/fabrication/vNNN/`, hors de la version. Le refaire
efface la découpe : les validations données avant ne correspondent plus à rien.

**Le verrou.** Valider une impression demande un code que seul Alexandre connaît. Il ouvre
une clé privée Ed25519 (scrypt, puis AES-GCM) qui signe la validation ; la clé publique la
contrôle. Un programme du Mac peut donc lire une validation, pas en fabriquer une, ni en
appelant l'API ni en écrivant dans la base. Cinq codes faux bloquent les essais 5 minutes.
Chaque refus est noté dans la table `events`.

**Ce qu'il ne couvre pas.** Un programme lancé avec les droits d'Alexandre pourrait
remplacer le fichier de clé par le sien, modifier Brick Factory, ou lire ce qui est tapé au
clavier. Dans le premier cas, les anciennes validations deviennent invalides et la
visionneuse affiche une autre date de choix du code. En H1, le code d'accès de la X2D
pourra être enfermé par le même code : sans lui, aucun programme ne pourra parler à la
vraie imprimante.

## Ce qu'ajoute P7

| Élément | Fichier |
|---|---|
| Lecture, contrôle et copie des photos | `sources/photos.py`, `bf photo check` |
| Services photos → 3D derrière une seule interface | `sources/reconstruct.py` |
| Choix du service, essais gardés, aperçu, travail en arrière-plan | `sources/photo3d.py`, `bf photo model` |
| Poussière, rotation, proportions, socle | `engine/adjust.py` |
| Remplissage d'une surface trouée ou en coquille (`seal`) | `engine/form.py` |
| Objet décrit par des volumes simples | `engine/sketch.py` |
| Forme lisse, imprimée sans briques | `shapes.py` |

Un service local (TRELLIS.2 sur Apple Silicon) demandera une classe de plus dans
`reconstruct.py` (`missing`, `run`) et une ligne dans `services` : le reste ne change pas.

Les démonstrations de Hugging Face changent sans prévenir : le programme lit d'abord la
liste de leurs fonctions et de leurs réglages, et explique ce qui a changé s'il ne peut plus
les appeler. L'objet reçu n'est jamais modifié ; les corrections sont refaites à chaque mise
en briques et notées dans `generation.json`.

## Ce qu'ajoute P8

| Élément | Fichier |
|---|---|
| Fenêtre Mac (Tauri) : page d'attente, menus, surveillance du moteur | `desktop/` |
| Construction et installation de l'app | `desktop.py`, `bf app install` |
| Sauvegarde et restauration | `project/backup.py`, `bf backup` |
| Mise à jour | `update.py`, `bf update` |

L'app ne contient pas le moteur : elle lance `bf app engine` dans le dépôt, qui démarre l'API
et renvoie son adresse, puis elle affiche la même page que le navigateur. Cette page n'a
accès à aucune fonction de l'app. L'app interroge `/api/health` toutes les 5 secondes :
moteur arrêté, elle le relance ; version changée, elle recharge la page.

Une sauvegarde ne contient ni `.env` ni la clé de validation. Restaurer retire toutes les
validations : sinon, une validation déjà utilisée pourrait servir une seconde fois.

Une visionneuse plus récente que le programme qui la cherche reste en place : après une mise
à jour, un Claude pas encore relancé n'arrête donc pas la nouvelle.

## Ce qu'ajoute P9

| Élément | Fichier |
|---|---|
| Parcours « Nouveau projet », dans un programme à part (`bf guide run`) | `guide/journey.py` |
| Travaux suivis par un fichier verrouillé | `jobs.py` (`launch`, `is_locked`) |
| État de chaque projet, « monté » | `guide/library.py` |
| Vignettes | `guide/pictures.py` |
| Diagnostic expliqué et réparations | `guide/help.py` |
| Routes | `api/guide.py` |
| Pages de l'app, une par fichier | `viewer/src/pages/`, `viewer/src/router.js` |

Un parcours est écrit dans `projects/_parcours/<id>/parcours.json`. Il enchaîne les fonctions
déjà utilisées par Claude, s'arrête pour poser une question, et ne valide jamais rien.

## Rangement et partage

| Élément | Fichier |
|---|---|
| Étiquettes | `guide/tags.py` |
| Fiche « vitrine », page et image PNG | `guide/showcase.py` |
| Export vers Studio, Rebrickable et BrickLink | `sources/exchange.py` |
| Statistiques, depuis l'historique des impressions | `guide/statistics.py` |
| Routes | `api/sharing.py` |

## Créer autrement

| Élément | Fichier |
|---|---|
| Trois versions d'une forme | `engine/variants.py` |
| Remplacement des couleurs | `project/palettes.py` |
| Modèle fait avec le stock | `engine/stock.py`, `engine/reuse.py` |
| Mécanismes, et ce qui bouge (`motion.json`) | `engine/motion.py` |
| Mosaïque (`mosaic.json`), minifig (`minifig.json`) | `engine/mosaic.py`, `engine/minifig.py` |
| Calculs longs, un par projet (`bf remix run`) | `remix.py` |
| Routes | `api/creation.py` |
| Écrans | `viewer/src/remix.js`, `viewer/src/pages/mosaic.js`, `viewer/src/pages/minifig.js` |

`generation.json` garde la source et les réglages d'une version : c'est ce qui permet de la
refaire. Un changement de couleur s'y ajoute (`recolor`), et survit donc aux versions suivantes.
Les pièces d'un mécanisme sont posées d'abord ; le moteur remplit autour sans entrer dans leur
débattement.

## Sets géants

| Élément | Fichier |
|---|---|
| Forme creuse, sections, place du mât, arbre | `engine/giant.py` |
| Solidité une fois monté, armature, socle, lest | `checks/solidity.py` |
| Demande, calcul à part (`bf giant run`), sections en briques | `giants.py` |
| Routes | `api/giants.py` |
| Écran et 3D en gros cubes | `viewer/src/pages/giant.js`, `viewer/src/giant-view.js` |

Un set géant n'est pas un projet : il vit dans `projects/_geants/<nom>/`, et la sauvegarde le
prend. Chaque section mise en briques est une version ordinaire du projet « <nom> sections ».
Hypothèses et limites : [sets-geants.md](sets-geants.md).

## Outils MCP

En place : `system_status`, `nominal_dimensions`, `profiles_list`, `parts_catalog`,
`part_build`, `calibration_generate`, `project_create/open/list`, `model_build`,
`preview_open`, `approval_status`, `set_search`, `set_import`, `set_part`,
`model_generate`,
`model_check`, `model_edit`, `model_variants`, `model_recolor`, `model_from_stock`,
`model_animate`, `model_progress`, `mosaic_create`, `minifig_create`, `giant_create`, `giant_status`,
`giant_section`, `set_instructions`, `instructions_build`,
`instructions_status`, `fabrication_plan`, `slice_plates`, `fabrication_status`,
`print_send`, `printer_status`, `inventory_update`, `filament_offers`, `photos_check`, `source_from_photos`,
`photos_status`, `backup_create`, `project_tags`, `project_showcase`, `project_export`,
`statistics`.

Prévu (plan v3, section 5.1) : `calibration_record`.
La liste de pièces (`bom_export`) est écrite avec les plateaux : `liste-pieces.csv`.
