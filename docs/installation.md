# Installation

## Installation automatique (recommandée)

```bash
./scripts/setup_mac.sh
```

Le script installe uv et Node.js, l'environnement Python complet, la
visionneuse, Bambu Studio, LeoCAD et Blender (Homebrew), crée `.env`,
télécharge la bibliothèque LDraw et le catalogue Rebrickable, construit l'app Mac
([app-mac.md](app-mac.md)), branche Claude, puis lance `bf doctor`. Sans Homebrew, uv, Node
et Rust viennent de leurs sites officiels ; les autres applications s'installent à la main. Il peut être relancé à tout moment.

Options : `--no-apps` (sans les applications), `--no-data` (sans téléchargements).

## Ce qui reste à faire à la main

| Élément | Pourquoi | Comment |
|---|---|---|
| Clé API Rebrickable | Recherche de sets (P3) | Rebrickable → Settings → API, puis `REBRICKABLE_API_KEY=...` dans `.env` |
| LPub3D (optionnel) | Retoucher une notice à la main : Brick Factory dessine déjà les siennes | `.dmg` macOS sur https://github.com/trevorsandy/lpub3d/releases, glisser dans /Applications |
| LDView (optionnel) | Conversion LDraw → STL de secours | https://github.com/tcobbs/ldview/releases |
| OrcaSlicer (optionnel) | Slicer de secours | `brew install --cask orcaslicer` |

LeoCAD et Blender sont eux aussi facultatifs. Au premier lancement de LPub3D et LeoCAD, indiquer le dossier de la
bibliothèque LDraw affiché par `uv run bf doctor`.

## Installation manuelle

```bash
brew install uv node
uv sync --all-extras                     # Python 3.12 + toutes les bibliothèques
(cd viewer && npm ci && npm run build)
brew install --cask bambu-studio leocad blender
cp .env.example .env                     # puis ajouter la clé Rebrickable
uv run bf setup ldraw
uv run bf setup catalog
uv run bf doctor
```

## Lire `bf doctor`

- `[ok]` prêt ; `[--]` manquant (le besoin et la phase sont indiqués) ; `[..]` optionnel.
- Un programme installé ailleurs que dans /Applications : renseigner son chemin
  dans `.env` (`BRICK_FACTORY_BAMBU_STUDIO=...`, voir `.env.example`).
- Ce qu'il faut faire est écrit à la fin, sous « À FAIRE ». La page **Dépannage** de l'app dit la
  même chose et répare d'un clic ce qui peut l'être ([app-guidee.md](app-guidee.md)).
- `uv run bf doctor --strict` renvoie une erreur s'il manque quelque chose.

## Brancher Claude

```bash
uv run bf connect
```

Puis quitter complètement Claude Desktop (Cmd+Q) et le rouvrir. Vérification :
demander « Montre-moi une brique 2×4 en rouge » ; le navigateur s'ouvre sur la
brique. Détails et dépannage : [claude-et-visionneuse.md](claude-et-visionneuse.md).

## Mettre à jour

```bash
uv run bf update
```

Détails : [app-mac.md](app-mac.md).
