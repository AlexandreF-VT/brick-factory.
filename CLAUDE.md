# Consignes pour Claude

Projet personnel d'Alexandre : briques compatibles LEGO en ABS sur Bambu Lab X2D
(une couleur par plateau) + notices de montage, piloté par Claude via MCP.
Le plan de référence est le plan v3 (phases P0–P8 logicielles, H1–H5 matérielles,
modèles M1–M10). Échanges avec Alexandre en français ; code et identifiants en anglais,
docstrings et messages utilisateur en français.

## Règles qui ne se discutent pas

- **Aucune impression sans validation explicite d'Alexandre.** `print_send` exige une
  validation signée avec son code, tapé par lui dans la visionneuse, et liée à l'empreinte
  du plateau découpé (`project/signing.py`, `project/prints.py`). Aucun outil MCP ne crée
  de validation ni ne reçoit le code. Ne jamais lui demander son code.
- **Ne jamais valider à la place d'Alexandre**, même pour un essai sur ses projets : ni
  `Store.approve`, ni `PrintDesk.approve`, ni les routes `/approval`, ni un clic automatisé. Les tests utilisent
  un dossier temporaire.
- **Départ de nuit** (`project/night.py`) : programmé par Alexandre seul, dans l'app, pour un plateau
  déjà validé ; aucun outil MCP. `print_rate` : ne jamais inventer une note d'impression.
- **Calibration** : ne jamais inventer ni compléter une note d'éprouvette, et ne mettre un profil
  en service (`calibration_apply`) que si Alexandre dit avoir vraiment imprimé et essayé.
- Pas d'extraction de clé Bambu ni de contournement de l'autorisation officielle :
  mode LAN + développeur ou Bambu Connect uniquement.
- Les cotes nominales (`parts/nominal.py`) ne contiennent que la géométrie LEGO
  théorique. Toute correction imprimante/filament va dans `geometry/` et les
  profils calibrés.
- Secrets (clé Rebrickable…) uniquement dans `.env` ou le trousseau, jamais dans Git.
- Dépôt **public** (GPL-3.0) : rien de dérivé de sets LEGO (modèles, notices, 3MF),
  aucun secret ni donnée personnelle ne doit y être versionné. Usage strictement personnel.

## Conventions

- Python 3.12+, `uv`. Bibliothèques lourdes dans les extras `cad` et `ldraw` :
  importer CadQuery, trimesh, pyldraw3… **à l'intérieur** des fonctions qui en ont
  besoin, pour que le cœur reste importable sans elles.
- Chaque projet repris est isolé derrière une petite interface et listé dans
  `THIRD_PARTY.md` (licence, mode de reprise).
- Outils MCP : renvoient un résumé court (chiffres, avertissements, lien), jamais
  de gros fichiers. SDK `mcp` v2 : `from mcp.server.mcpserver import MCPServer`.
- Outils MCP : déclarés avec `@tool` (`mcp_server/server.py`) ; lever `BrickFactoryError`
  pour une erreur prévue, le SDK masque le texte des autres.
- Augmenter la version (`pyproject.toml`, `uv lock`, `viewer/package.json` et son lock) à chaque
  livraison : c'est elle qui fait remplacer une visionneuse déjà ouverte.
- `desktop/` (app Tauri) : tout changement y fait reconstruire l'app sur le Mac, plusieurs
  minutes ; n'y toucher que pour l'app elle-même. Garder la page sans accès à l'app (aucune
  « capability »).
- Pages de l'app : une par fichier dans `viewer/src/pages/`, sans clic ni étape qui valide à la
  place d'Alexandre. Mesures : la suite de Fibonacci, par les variables `--f…` et `--t…` de
  `viewer/src/style.css`. Cible : le WebKit de macOS 12 (ni `@container`, ni CSS imbriqué).
  Couleurs : toujours les variables `light-dark()` de `style.css` ; en JS, `isDark()` et `THEME`
  de `display.js`. Textes en `rem`, et seuils de largeur par les classes `.tight` et `.tighter` :
  la taille du texte est réglable. Nouvelle page : l'ajouter à la visite guidée (`visit.js`).
- Supprimer un projet (`guide/trash.py`) : Alexandre seul, dans l'app ; aucun outil MCP.
- Notice sur l'iPhone ou l'iPad (`api/share.py`) : serveur à part, en lecture seule, ouvert par
  Alexandre seul dans l'app. L'app complète, elle, n'écoute que sur 127.0.0.1 : ne pas l'ouvrir
  au réseau.
- Restaurer une sauvegarde remplace tous les projets : seulement à la demande d'Alexandre.
- Programmes externes (Bambu Studio, LeoCAD, LPub3D, Blender, LDView) : trouvés par
  `config.find_tool`, signalés par `bf doctor`.

## Vérifications avant chaque PR

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest
cd viewer && npm run build
cd desktop/src-tauri && cargo fmt --check && cargo test   # si desktop/ change
```
