# Projets tiers repris

Principe (plan v3, section 4) : prendre ce qui existe et fonctionne,
l'envelopper derrière une petite interface, ne réécrire que ce qui manque.

**Reprise** : *Tel quel* = dépendance non modifiée ; *Enveloppé* = programme
externe appelé par notre code ; *Adapté* = code copié puis modifié dans ce
dépôt ; *Référence* = on s'en inspire (cotes, algorithmes), sans code copié.

## Licences

Le dépôt est public depuis le 20/12/2026 et le code de Brick Factory est publié
sous **GPL-3.0-or-later** (fichier `LICENSE`), ce qui est compatible avec
toutes les reprises ci-dessous (MIT, Apache-2.0, Unlicense, GPL). Les
programmes AGPL ou GPL-2.0 (Bambu Studio, OrcaSlicer, LeoCAD, LDView, Blender)
sont seulement appelés comme programmes externes, sans code copié.

Les données téléchargées (bibliothèque LDraw, catalogue Rebrickable) et tout ce
qui dérive de sets LEGO (modèles, notices, fichiers d'impression) restent hors
Git, pour un usage strictement personnel.

## Inventaire

État au 23/12/2026. « Installé » = présent dans `pyproject.toml` / `uv.lock`
ou dans `scripts/setup_mac.sh`.

| Projet | Licence | Reprise | Phase | État |
|---|---|---|---|---|
| [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) (`mcp` 2.x) | MIT | Tel quel | P2 | installé |
| [FastAPI](https://github.com/fastapi/fastapi), [Uvicorn](https://github.com/encode/uvicorn) | MIT / BSD-3 | Tel quel | P2 | installé |
| [python-multipart](https://github.com/Kludex/python-multipart) | Apache-2.0 | Tel quel (envoi des photos et fichiers depuis l'app) | P9 | installé |
| [Typer](https://github.com/fastapi/typer), [Pydantic](https://github.com/pydantic/pydantic), [platformdirs](https://github.com/tox-dev/platformdirs) | MIT | Tel quel | P0 | installé |
| [cryptography](https://github.com/pyca/cryptography) | Apache-2.0 / BSD-3 | Tel quel (signature des validations d'impression) | P6 | installé |
| [CadQuery](https://github.com/CadQuery/cadquery) | Apache-2.0 | Tel quel | P1 | installé (extra `cad`) |
| [trimesh](https://github.com/mikedh/trimesh) | MIT | Tel quel | P1/P4 | installé (extra `cad`) |
| [manifold3d](https://github.com/elalish/manifold) | Apache-2.0 | Tel quel | P1/P4 | installé (extra `cad`) |
| [NetworkX](https://github.com/networkx/networkx) | BSD-3 | Tel quel (requis par trimesh pour réorienter les maillages LDraw) | P1 | installé (extra `cad`) |
| [SciPy](https://github.com/scipy/scipy), avec le solveur [HiGHS](https://github.com/ERGO-Code/HiGHS) | BSD-3 / MIT | Tel quel | P4 | installé (extra `cad`) |
| [Pillow](https://github.com/python-pillow/Pillow) | MIT-CMU | Tel quel (textures des fichiers 3D) | P4 | installé (extra `cad`) |
| [ReportLab](https://pypi.org/project/reportlab/) | BSD-3 | Tel quel (écriture du PDF de la notice) | P5 | installé (extra `cad`) |
| [lxml](https://github.com/lxml/lxml) | BSD-3 | Tel quel (lecture des 3MF) | P4 | installé (extra `cad`) |
| [pyldraw3](https://pypi.org/project/pyldraw3/) | GPL-3.0 | Tel quel | P3/P5 | installé (extra `ldraw`) |
| [rebrickable](https://pypi.org/project/rebrickable/) (hbmartin) | GPL-3.0 | Tel quel (à l'import, on écarte les liens vers des pièces supprimées, qu'elle refuse) | P3 | installé (extra `ldraw`) |
| [three.js](https://github.com/mrdoob/three.js) + LDrawLoader | MIT | Tel quel | P2 | installé (`viewer/`) |
| [Rubik](https://fontsource.org/fonts/rubik) (police, Fontsource) | OFL-1.1 | Tel quel | P9 | installé (`viewer/`) |
| [Vite](https://github.com/vitejs/vite) | MIT | Tel quel | P2 | installé (`viewer/`) |
| Bibliothèque de pièces [LDraw](https://library.ldraw.org) | CCAL 2.0 / CC BY 2.0 | Tel quel (téléchargée, hors Git) | P1/P3 | `bf setup ldraw` |
| Modèles de sets de l'[OMR LDraw](https://library.ldraw.org/omr/sets) | CCAL 2.0 / CC BY (selon le fichier) | Tel quel (téléchargés un par un, hors Git, auteur cité dans le projet) | P3 | `bf set import` |
| Notices d'origine du [site LEGO](https://www.lego.com/service/building-instructions) et d'[Internet Archive](https://archive.org/details/lego-set-instructions) | Droits réservés aux auteurs | Tel quel (téléchargées à la demande, hors Git, usage personnel) | P5 | `bf set manual` |
| Catalogue [Rebrickable](https://rebrickable.com/api/) | Conditions de l'API (attribution, pas de revente) | Tel quel (téléchargé, hors Git) | P3 | `bf setup catalog` |
| [Bambu Studio](https://github.com/bambulab/BambuStudio) (CLI) | AGPL-3.0 | Enveloppé (ses profils X2D et ABS sont lus dans l'application installée, jamais recopiés ici) | P6 | `setup_mac.sh` |
| [OrcaSlicer](https://github.com/SoftFever/OrcaSlicer) (CLI, secours) | AGPL-3.0 | Enveloppé | P6 | optionnel |
| [LeoCAD](https://github.com/leozide/leocad) | GPL-2.0 | Référence (peut ouvrir nos fichiers LDraw ; non appelé) | P5 | `setup_mac.sh` |
| [LPub3D](https://github.com/trevorsandy/lpub3d) | GPL-3.0 | Référence (méta-commandes LPub écrites dans notre fichier à étapes ; non appelé) | P5 | optionnel, installation manuelle (docs) |
| [LDView](https://github.com/tcobbs/ldview) | GPL-2.0 | Enveloppé | P1 | optionnel |
| [Blender](https://www.blender.org) | GPL-2.0+ | Non utilisé : la notice a son propre dessin | P5 | `setup_mac.sh` |
| [LEGO.scad](https://github.com/cfinke/LEGO.scad) (cfinke) | MIT | Référence (principes portés en CadQuery, code réécrit : nervures 0,7 mm, trous Technic, pentes) | P1 | fait (`parts/cad.py`) |
| [ldr_tools / ldr_tools_blender](https://github.com/ScanMountGoat/ldr_tools_blender) | MIT | Enveloppé | P1/P5 | à venir (pas de paquet PyPI au 20/12) ; en attendant, lecteur LDraw minimal écrit par nous (`sources/ldraw_geometry.py`) pour comparer les encombrements |
| [buildinginstructions.js](https://github.com/LasseD/buildinginstructions.js) | Unlicense | Non repris : notice et étapes 3D écrites par nous | P5 | — |
| [BrickGPT](https://github.com/AvaLovelace1/BrickGPT) | MIT (hors sous-modules) | Référence (principes « défaire et refaire » et retenue d'un tenon de 0,98 N ; code écrit par nous, car le sien dépend de Gurobi et d'une petite grille) | P4 | fait (`engine/`, `checks/`) |
| [StableLego](https://github.com/intelligent-control-lab/StableLego) | MIT | Référence (équilibre des forces, décrit dans l'article ; aucun code copié) | P4 | fait (`checks/stability.py`) |
| [ImportLDraw](https://github.com/TobyLobster/ImportLDraw) | GPL | Non repris (servait à Blender) | P5 | — |
| [bambulabs_api](https://github.com/BambuTools/bambulabs_api) | MIT | Adapté | H1 | à venir |
| bambu-printer-mcp, bambu-mcp, Kiln | variées | Référence | P2/P6 | — |
| Bambuddy (maziggy) | libre | Référence / diagnostic | H1 | — |
| bambulab-virtual-printer | à vérifier | À évaluer pour le protocole réseau ; l'imprimante simulée de P6 est écrite par nous | H1 | — |
| [gradio-client](https://github.com/gradio-app/gradio) | Apache-2.0 | Tel quel | P7 | installé (extra `photo`) |
| [TRELLIS.2](https://huggingface.co/spaces/microsoft/TRELLIS.2) et [TRELLIS](https://huggingface.co/spaces/trellis-community/TRELLIS) (Microsoft), démonstrations Hugging Face | MIT (la page du projet demande un usage non commercial) | Enveloppé (service en ligne gratuit) | P7 | `bf photo model` |
| [Tripo](https://developers.tripo3d.ai) | conditions du service | Enveloppé (repli, avec clé) | P7 | optionnel |
| Meshy | conditions du service | Écarté : pas d'offre gratuite trouvée pour son API | P7 | non utilisé |
| [Tauri](https://github.com/tauri-apps/tauri) et son extension [dialog](https://github.com/tauri-apps/plugins-workspace) | MIT / Apache-2.0 | Tel quel | P8 | installé (`desktop/`), `bf app install` |
| [Rust](https://www.rust-lang.org) (rustup) | MIT / Apache-2.0 | Enveloppé (construit l'app) | P8 | `bf app install` |
| [Rubik](https://github.com/googlefonts/rubik) (police) | OFL-1.1 | Tel quel (`guide/fonts/`, licence jointe) | Vitrine | inclus |
| [Tableau des couleurs LDraw / BrickLink](https://wiki.ldraw.org/wiki/User:Owen_Burgoyne/LDraw_Colour_Comparison_Chart) | wiki LDraw | Référence (numéros de couleurs) | Export | fait (`sources/exchange.py`) |

## Écartés

- **Hunyuan3D** (Tencent) : licence qui exclut l'Union européenne.
- **Gurobi** : gratuit seulement pour les universitaires ; remplacé par HiGHS.
- Bibliothèques Bambu qui extraient une clé d'un téléphone rooté : on reste sur le
  mode LAN + développeur officiel ou Bambu Connect.
