# Profils calibrés

Chaque calibration validée (phases P1 puis H2) écrit ici un fichier
`<imprimante>__<buse>__<filament>__<couleur>.toml` contenant les décalages
mesurés (tenons, tubes, plots, trous Technic) et la compensation de retrait.

Format : voir `CalibrationProfile` dans `src/brick_factory/geometry/fabrication.py`
(sections `[fabrication]` et `[fabrication.offsets]`). Utilisation :
`bf part build 3001 --calibration profiles/calibrations/<fichier>.toml`.

Aucun fichier pour l'instant : la X2D n'est pas encore achetée.
