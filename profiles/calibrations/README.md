# Profils calibrés

La page « Calibration » de l'app écrit ici un fichier
`<imprimante>__<buse>__<filament>__<couleur>.toml` par ABS calibré : décalages de serrage et
retrait, calculés depuis les notes données aux éprouvettes. Ne pas le modifier à la main, il est
recalculé à chaque note.

Ces fichiers ne vont pas dans Git : ils sont propres à une imprimante. `bf backup` les garde.
Format : `CalibrationProfile`, dans `src/brick_factory/geometry/fabrication.py`.
