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
4. **Garde-fou d'impression** : un jeton de validation, créé seulement par une
   action d'Alexandre, est lié à l'empreinte des fichiers (`project/hashing.py`).
   L'imprimante (`printer/`) refuse de démarrer sans jeton.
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
que pour son usage : `model` aujourd'hui, `print` en P6.

**Limite du garde-fou.** Aucun outil MCP ne valide, et le jeton n'est jamais
montré à Claude. Mais un programme lancé sur le Mac avec tes droits (par
exemple Claude Code autorisé à exécuter des commandes) pourrait appeler l'API
locale. La règle de `CLAUDE.md` l'interdit ; ce n'est pas un verrou technique.
À traiter avant P6/H1, quand une validation pourra lancer une impression.

## Ce qu'ajoute P3

| Élément | Fichier |
|---|---|
| Import d'un set, de bout en bout | `sources/set_import.py`, `bf set import` |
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

## Outils MCP

En place : `system_status`, `nominal_dimensions`, `profiles_list`, `parts_catalog`,
`part_build`, `calibration_generate`, `project_create/open/list`, `model_build`,
`preview_open`, `approval_status`, `set_search`, `set_import`, `model_generate`,
`model_check`, `model_edit`, `set_instructions`, `instructions_build`,
`instructions_status`.

Prévus (plan v3, section 5.1) : `source_from_photos`,
`bom_export`, `fabrication_plan`,
`slice_plates`, `print_send`, `printer_status`,
`calibration_record`, `inventory_update`.
