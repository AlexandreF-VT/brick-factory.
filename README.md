# Brick Factory

Atelier logiciel personnel qui conçoit, vérifie et fabrique des briques
compatibles LEGO® en ABS sur une **Bambu Lab X2D** (une couleur par plateau),
avec une **notice de montage** au niveau d'une notice LEGO. Tout se pilote en
langage naturel depuis **Claude** grâce à un serveur MCP local, avec une
visionneuse 3D dans le navigateur pour voir et valider.

> Projet personnel, sans but commercial. LEGO® est une marque du groupe LEGO,
> qui n'est pas associé à ce projet et ne le soutient pas. Le code est publié
> sous licence [GPL-3.0](LICENSE) ; les projets repris et leurs licences sont
> listés dans [THIRD_PARTY.md](THIRD_PARTY.md). Aucun fichier de set, notice ou
> modèle dérivé d'un produit LEGO n'est versionné dans ce dépôt.

## État d'avancement

| Phase | Contenu | État |
|---|---|---|
| P0 | Fondations : dépôt, uv, CI, diagnostic, squelettes | terminée |
| P1 | Pièces paramétriques (CadQuery) + éprouvettes M1–M3 | terminée : 106 pièces paramétriques, conversion LDraw avec connecteurs calibrés, M1–M3 |
| P2 | Serveur MCP + visionneuse + bouton Valider | terminée : projets, versions, affichage 3D, validation |
| P3 | Sets existants (Rebrickable, LDraw OMR) | terminée : recherche, import, contrôle de l'inventaire, planche de pièces pour les sets sans modèle 3D |
| P4 | Contrôles et moteur de décomposition | terminée : forme 3D → briques, contrôle des liaisons, collisions et stabilité, modifications ciblées |
| P5 | Notice de montage | terminée : ordre de montage, sous-ensembles, PDF, étapes en 3D, retouches |
| P6 | Fabrication, découpe, imprimante simulée | terminée : plateaux d'une couleur, découpe par Bambu Studio, validation par code, impression simulée |
| P7 | Photos → 3D (TRELLIS.2 en ligne) | terminée : photos ou description → objet 3D → briques (essai d'un objet réel scanné à faire) |
| P8 | Finitions, app Mac (Tauri) | prête : app Mac, mise à jour en une commande, sauvegardes ; version 1.0 |
| **P9** | Usage sans commande | **prête** : parcours « Nouveau projet », bibliothèque, dépannage, revue de design ; version 1.1 |

Le plan complet (v3) est dans le dossier du projet Claude.

## Installation sur le Mac

Prérequis : macOS 11 ou plus récent et Git ([Homebrew](https://brew.sh) si ton Mac est Apple Silicon ; sur un Mac Intel, le script s’en passe). Le script installe le
reste (uv, Node, Rust, l'app…), télécharge les données et branche Claude.

```bash
cd ~ && git clone https://github.com/AlexandreF-VT/brick-factory. brick-factory && ./brick-factory/scripts/setup_mac.sh
```

Ensuite, `uv run bf update` met tout à jour et `uv run bf backup create` sauvegarde les
projets : [docs/app-mac.md](docs/app-mac.md). Pour créer un projet dans l'app, sans commande :
[docs/app-guidee.md](docs/app-guidee.md). Pour imprimer un objet sans briques :
[docs/formes-3d.md](docs/formes-3d.md).

Détails, installation manuelle et dépannage : [docs/installation.md](docs/installation.md).

### Clé API Rebrickable

Crée la clé (gratuite) dans *Rebrickable → Settings → API*, puis range-la
**uniquement** dans un fichier `.env` à la racine du dépôt (ignoré par Git) :

```bash
cp .env.example .env
# puis éditer .env : REBRICKABLE_API_KEY=ta_cle
```

Ne la colle jamais dans une conversation ni dans un fichier suivi par Git.

## Utilisation

```bash
uv run bf doctor             # état de l'installation
uv run bf nominal            # cotes nominales du système (mm)
uv run bf setup ldraw        # télécharge la bibliothèque LDraw
uv run bf setup catalog      # télécharge le catalogue Rebrickable hors ligne
uv run bf part list          # catalogue des pièces paramétriques
uv run bf part build 3001    # STL d'une brique 2×4 (profil ABS par défaut)
uv run bf part build 6091    # pièce hors catalogue : conversion LDraw, connecteurs calibrés
uv run bf part verify        # tout le catalogue : maillages + comparaison LDraw
uv run bf calibration generate M1   # éprouvettes M1 (ou M2, M3, all)
uv run bf preview 3001 --color bleu   # montre une pièce dans la visionneuse
uv run bf set search "fire truck" --max-parts 300   # cherche un set (nom anglais ou numéro)
uv run bf set import 889     # importe un set et contrôle son inventaire
uv run bf model generate maison --example maison   # forme 3D → briques (ou --file objet.stl)
uv run bf photo model tasse ~/Pictures/tasse/*.jpg   # photos → objet 3D (service en ligne)
uv run bf model generate tasse --photos tasse       # objet 3D → briques
uv run bf model check maison # emboîtement, collisions, stabilité
uv run bf notice 889 --open  # notice d'un set : calculée, sinon celle d'origine
uv run bf notice maison      # notice de montage en PDF (A4 paysage)
uv run bf plates 889         # plateaux d'impression, une couleur chacun, découpés
uv run bf printer status     # imprimante (simulée pour l'instant)
uv run bf connect            # branche Claude Desktop
uv run bf app install        # construit et installe l'app Mac
uv run bf update             # met tout à jour (sauvegarde d'abord)
uv run bf backup create      # sauvegarde tous les projets
uv run bf serve api          # API + visionneuse sur http://127.0.0.1:8765
uv run bf serve mcp          # serveur MCP (lancé par Claude, pas à la main)
```

### Brancher Claude

```bash
uv run bf connect        # règle Claude Desktop et affiche la commande pour Claude Code
```

Quitter complètement Claude Desktop (Cmd+Q) puis le rouvrir. Les autres
serveurs MCP déjà réglés sont conservés, et l'ancien fichier de réglages est
gardé à côté. Ensuite, demander par exemple :

- « Quel est l'état de Brick Factory ? »
- « Montre-moi une brique 2×4 en rouge »
- « Crée un projet "petite maison" et construis-la avec une trentaine de briques »
- « Importe le set 889 et montre-le-moi » (guide : [docs/sets-existants.md](docs/sets-existants.md))
- « Transforme l'exemple maison en briques » ou « Transforme ~/Downloads/objet.stl en briques, 30 tenons de long » (guide : [docs/formes-en-briques.md](docs/formes-en-briques.md))
- « Transforme mes photos ~/Pictures/tasse en briques » ou « Construis un phare rouge et blanc » (guide : [docs/photos-en-briques.md](docs/photos-en-briques.md))
- « Propose trois versions de la maison », « Fais-la avec mes pièces », « Que la voiture roule » ou « Fais une mosaïque de cette photo » (guide : [docs/creation.md](docs/creation.md))
- « Fais-moi un arbre géant de 6 m, et dis-moi s'il tient debout » (guide : [docs/sets-geants.md](docs/sets-geants.md))
- « Fais la notice de la petite maison » (guide : [docs/notice.md](docs/notice.md))
- « Prépare une plaque de calibration M1 en rouge » ou « Mets le set 889 dans la file d'impression » (guide : [docs/calibration-et-imprimante.md](docs/calibration-et-imprimante.md))
- « Exporte la petite maison pour Rebrickable » ou « Écris le résumé de sa vitrine » (guide : [docs/app-guidee.md](docs/app-guidee.md))
- « Prépare les plateaux du set 889 et montre-les-moi » (guide : [docs/fabrication.md](docs/fabrication.md))

### Visionneuse

Claude l'ouvre tout seul dans l'app Mac, ou dans le navigateur sans elle
(http://127.0.0.1:8765), et la met à jour. Sans Claude : `uv run bf preview brick_2x4 --color rouge`. On y fait
tourner le modèle, on clique une pièce pour la reconnaître, on écarte les
pièces, on suit les étapes, et on **valide** une version. Guide complet :
[docs/claude-et-visionneuse.md](docs/claude-et-visionneuse.md).

```bash
cd viewer && npm ci && npm run build   # compile dans viewer/dist
npm run dev                                 # développement : http://localhost:5173
```

## Développement

```bash
uv sync --all-extras        # tout installer, y compris CadQuery et pyldraw3
uv run pytest               # tests
uv run ruff check . && uv run ruff format --check .
uv run mypy
```

- Python 3.12+, dépendances figées dans `uv.lock`.
- Extras : `cad` (CadQuery, trimesh, manifold3d, SciPy, ReportLab), `ldraw` (pyldraw3, rebrickable), `photo` (gradio-client), `all`.
- La CI GitHub Actions (un job Linux, sur chaque PR) lance lint, typage, tests et la compilation de la visionneuse. Un second job construit et ouvre l'app sur un Mac Intel et un Mac Apple Silicon quand elle change.
- Architecture et règles : [docs/architecture.md](docs/architecture.md) et [CLAUDE.md](CLAUDE.md).

## Arborescence

```
src/brick_factory/
  parts/          pièces paramétriques, cotes nominales, connecteurs (P1)
  geometry/       nominal → fabrication : tolérances, retrait ABS (P1)
  sources/        LDraw, Rebrickable, maillages, photos → 3D (P0, P3, P7)
  engine/         voxelisation, placement (P4)
  checks/         géométrie, assemblage, stabilité (P4)
  instructions/   ordre de montage, rendus, PDF (P5)
  fabrication/    profils, lots de couleur, plateaux, découpe (P6)
  printer/        adaptateurs : simulé, LAN X2D, Bambu Connect (P6, H1)
  calibration/    éprouvettes, mesures, profils calibrés (P1, H2)
  project/        projets, versions, validations, empreintes (P2)
  api/            FastAPI locale (P2)
  mcp_server/     outils exposés à Claude (P2)
  desktop.py      installation de l'app Mac (P8)
viewer/           visionneuse three.js + Vite
desktop/          app Mac (Tauri)
profiles/         X2D, filaments ABS, calibrations
tests/            tests automatiques
docs/             installation, architecture, cotes, pièces et calibration
projects/         tes projets (hors Git)
```
