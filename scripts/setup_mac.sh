#!/usr/bin/env bash
# Installation complète de Brick Factory sur macOS (phase P0).
# Relançable sans risque : chaque étape vérifie ce qui est déjà là.
#
#   ./scripts/setup_mac.sh            tout installer
#   ./scripts/setup_mac.sh --no-apps  sans les applications (Bambu Studio, LeoCAD, Blender)
#   ./scripts/setup_mac.sh --no-data  sans télécharger LDraw ni le catalogue Rebrickable
set -euo pipefail

cd "$(dirname "$0")/.."

WITH_APPS=1
WITH_DATA=1
for arg in "$@"; do
  case "$arg" in
    --no-apps) WITH_APPS=0 ;;
    --no-data) WITH_DATA=0 ;;
    *) echo "option inconnue : $arg" >&2; exit 2 ;;
  esac
done

step() { printf '\n==> %s\n' "$1"; }

if [[ "$(uname)" != "Darwin" ]]; then
  echo "Ce script est prévu pour macOS. Sous Linux : uv sync --all-extras puis uv run bf doctor." >&2
  exit 1
fi

if ! command -v brew >/dev/null 2>&1; then
  echo "Homebrew est nécessaire : https://brew.sh" >&2
  exit 1
fi

step "Outils de développement (uv, Node.js)"
command -v uv >/dev/null 2>&1 || brew install uv
command -v node >/dev/null 2>&1 || brew install node

step "Environnement Python (CadQuery, trimesh, pyldraw3, rebrickable, MCP…)"
uv sync --all-extras

step "Visionneuse (three.js)"
(cd viewer && npm install && npm run build)

if [[ "$WITH_APPS" == 1 ]]; then
  step "Applications externes (Bambu Studio, LeoCAD, Blender)"
  for cask in bambu-studio leocad blender; do
    if brew list --cask "$cask" >/dev/null 2>&1; then
      echo "$cask : déjà installé"
    else
      brew install --cask "$cask"
    fi
  done
  echo
  echo "LPub3D n'a pas de paquet Homebrew : télécharger le .dmg macOS sur"
  echo "  https://github.com/trevorsandy/lpub3d/releases"
  echo "et le glisser dans /Applications (détails : docs/installation.md)."
fi

if [[ ! -f .env ]]; then
  step "Fichier .env"
  cp .env.example .env
  echo "Créé .env : ajoute ta clé Rebrickable (REBRICKABLE_API_KEY=...)."
fi

if [[ "$WITH_DATA" == 1 ]]; then
  step "Bibliothèque de pièces LDraw"
  uv run bf setup ldraw || echo "Échec du téléchargement LDraw : relancer uv run bf setup ldraw"

  step "Catalogue Rebrickable hors ligne"
  uv run bf setup catalog || echo "Échec du catalogue : vérifier la clé dans .env puis relancer uv run bf setup catalog"
fi

step "Diagnostic"
uv run bf doctor
