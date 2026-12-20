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
| Téléchargement LDraw et Rebrickable | `sources/setup.py`, `bf setup ldraw|catalog` |
| Empreintes de fichiers (base du jeton) | `project/hashing.py` |
| Interface imprimante + imprimante simulée | `printer/` |
| API locale + visionneuse | `api/app.py`, `viewer/` |
| Serveur MCP (3 outils en lecture seule) | `mcp_server/server.py` |

## Outils MCP prévus (plan v3, section 5.1)

`project_create/open/list`, `set_search/set_import`, `source_import_mesh`,
`source_from_photos`, `model_generate`, `model_edit`, `model_check`,
`preview_open`, `instructions_build`, `bom_export`, `fabrication_plan`,
`slice_plates`, `approval_status`, `print_send`, `printer_status`,
`calibration_generate/record`, `inventory_update`.
