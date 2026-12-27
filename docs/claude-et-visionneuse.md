# Claude et la visionneuse (P2)

## Brancher Claude Desktop

```bash
uv run bf connect
```

La commande ajoute `brick-factory` au fichier de réglages de Claude Desktop, sans
toucher au reste. Quitter Claude Desktop avec Cmd+Q, puis le rouvrir. Pour
Claude Code, copier la commande `claude mcp add …` affichée.

## Demander

| Tu dis | Claude utilise |
|---|---|
| « Montre-moi une brique 2×4 en rouge » | `preview_open` |
| « Crée un projet "tour" et construis une tour de 6 étages » | `project_create`, `model_build`, `preview_open` |
| « Mets le toit en gris foncé » | `project_open`, `model_edit` (nouvelle version) |
| « Transforme cette forme en briques » | `model_generate`, `preview_open` ([guide](formes-en-briques.md)) |
| « Est-ce que ça tient ? » | `model_check` |
| « Fais la notice » puis « Coupe l'étape 12 en deux » | `instructions_build`, `instructions_status`, `preview_open` ([guide](notice.md)) |
| « Montre la version 1, éclatée » | `preview_open` |
| « Importe le set 889 et montre-le-moi » | `set_import`, `preview_open` ([guide](sets-existants.md)) |
| « Je veux seulement le vaisseau du set 7140 » | `set_import`, `set_part` ([guide](sets-existants.md)) |
| « Avec Brick Factory, fais la notice du set 889 » | `set_instructions` |
| « Sauvegarde mes projets » | `backup_create` ([guide](app-mac.md)) |
| « Est-ce que j'ai validé ? » | `approval_status` |

Chaque changement crée une **nouvelle version** ; les anciennes restent
visibles dans le menu « Version ».

Chaque modèle construit, généré ou modifié est contrôlé : emboîtement, collisions,
stabilité. Le résultat est dans la réponse de Claude et dans la visionneuse, sous
« Contrôle du montage », où un clic isole les pièces en cause (les autres deviennent
transparentes).

## Dans la visionneuse

- Glisser pour tourner, molette pour zoomer, clic droit pour déplacer.
- Cliquer une pièce : nom, couleur, position et étape.
- « Monter en 3D » : les étapes de la notice, qui s'assemblent sous tes yeux, avec les
  nouvelles pièces entourées d'orange (flèches gauche et droite du clavier). À côté : le PDF,
  les pièces par sachet, et le lien pour l'iPhone ou l'iPad ([notice.md](notice.md)).
- « Écarter les pièces » : vue éclatée. « Étape » : montage pas à pas.
- **Valider la version N** : ta validation, pour ces fichiers exactement et pour
  24 h. Un fichier modifié l'annule. Elle porte sur le modèle ; lancer une
  impression demande une validation à part, avec ton code ([fabrication.md](fabrication.md)).

Avec la bibliothèque LDraw (`bf setup ldraw`), toutes les pièces LDraw sont
affichables. Sans elle, les 106 pièces du catalogue sont dessinées depuis nos
modèles CadQuery.

## Repère des modèles

`x` va vers la droite et `y` vers le fond, en tenons ; `z` est le dessous de la
pièce, en hauteurs de plaque (une brique = 3). La position est le coin avant
gauche de la pièce après rotation. Une pièce `AxB` occupe A tenons en `x` et B
en `y` ; `rot=90` les échange. Les axes et pins Technic sont couchés, à la
hauteur des trous d'une brique Technic posée une plaque plus bas.

## Dépannage

| Message | Que faire |
|---|---|
| « visionneuse non compilée » | `cd viewer && npm install && npm run build` |
| « le port 8765 est pris » | ajouter `BRICK_FACTORY_API_PORT=8766` dans `.env` |
| « Moteur arrêté » dans la page | redemander à Claude d'afficher le modèle |
| Claude ne voit pas les outils | `uv run bf connect`, puis Cmd+Q et rouvrir |

Le journal de la visionneuse est `viewer.log`, dans le dossier `data_dir` affiché
par `uv run bf paths`.
