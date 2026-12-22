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

MACOS_MAJOR="$(sw_vers -productVersion | cut -d. -f1)"
if (( MACOS_MAJOR < 11 )); then
  echo "macOS 11 (Big Sur) ou plus récent est nécessaire (CadQuery). Version actuelle : $(sw_vers -productVersion)." >&2
  exit 1
fi

# Homebrew ne s'installe plus sur les Mac Intel (Homebrew 7, 2026) : on s'en passe
# s'il est absent, avec les installateurs officiels de chaque outil.
HAS_BREW=0
command -v brew >/dev/null 2>&1 && HAS_BREW=1
echo "Mac $(uname -m), macOS $(sw_vers -productVersion), Homebrew : $([[ $HAS_BREW == 1 ]] && echo oui || echo non)"

step "Outils de développement (uv, Node.js)"
if ! command -v uv >/dev/null 2>&1; then
  if [[ $HAS_BREW == 1 ]]; then
    brew install uv
  else
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
  fi
fi
HAS_NODE=1
if ! command -v node >/dev/null 2>&1; then
  if [[ $HAS_BREW == 1 ]]; then
    brew install node
  else
    HAS_NODE=0
    echo "Node.js absent : installe Node 22 (fichier .pkg ; Node 24+ exige macOS 13.5) depuis"
    echo "  https://nodejs.org/dist/latest-v22.x/  puis relance ce script (la visionneuse sera sautée)."
  fi
fi

step "Environnement Python (CadQuery, trimesh, pyldraw3, rebrickable, MCP…)"
uv sync --all-extras

if [[ $HAS_NODE == 1 ]]; then
  step "Visionneuse (three.js)"
  (cd viewer && npm install && npm run build)
fi

if [[ "$WITH_APPS" == 1 ]]; then
  step "Applications externes (Bambu Studio, LeoCAD, Blender)"
  if [[ $HAS_BREW == 1 ]]; then
    for cask in bambu-studio leocad blender; do
      if brew list --cask "$cask" >/dev/null 2>&1; then
        echo "$cask : déjà installé"
      else
        brew install --cask "$cask"
      fi
    done
  else
    echo "Sans Homebrew, installe ces applications à la main (glisser dans /Applications) :"
    echo "  Bambu Studio : https://bambulab.com/fr/download/studio"
    echo "  LeoCAD       : https://www.leocad.org/download.html"
    if [[ "$(uname -m)" == "x86_64" ]]; then
      echo "  Blender      : version 4.5 LTS (la dernière pour Mac Intel) : https://www.blender.org/download/lts/4-5/"
    else
      echo "  Blender      : https://www.blender.org/download/"
    fi
  fi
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

if [[ $HAS_BREW == 0 ]] && ! grep -qs '.local/bin/env' "$HOME/.bash_profile"; then
  # Le Terminal en bash ne lit pas toujours le fichier modifié par l'installateur de uv.
  echo '. "$HOME/.local/bin/env"' >> "$HOME/.bash_profile"
fi
echo
echo "Dans ce Terminal, tape d'abord :  source \"\$HOME/.local/bin/env\""
echo "(ou ouvre un nouveau Terminal) pour que la commande uv soit trouvée."
echo "Pour brancher Claude Desktop :  uv run bf connect"
