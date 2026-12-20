"""Brick Factory : briques compatibles LEGO imprimées en 3D et notices de montage.

Le moteur est découpé en modules qui suivent les phases du plan v3 :

- ``parts``        pièces paramétriques, connecteurs, correspondance LDraw (P1)
- ``geometry``     passage nominal → fabrication : tolérances, retrait ABS (P1)
- ``sources``      LDraw, Rebrickable, maillages, photos → 3D (P3, P7)
- ``engine``       voxelisation, placement, optimisation (P4)
- ``checks``       géométrie, assemblage, stabilité, fabricabilité (P4)
- ``instructions`` ordre de montage, rendus, mise en page de la notice (P5)
- ``fabrication``  lots de couleur, plateaux, slicing, rapports (P6)
- ``printer``      adaptateurs d'imprimante : simulé, LAN X2D, Bambu Connect (P6, H1)
- ``calibration``  éprouvettes, mesures, ajustement des profils (P1, H2)
- ``project``      modèle de données, versions, validations (P2)
- ``api``          API locale FastAPI pour la visionneuse (P2)
- ``mcp_server``   outils exposés à Claude (P2)
"""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("brick-factory")
except PackageNotFoundError:  # pragma: no cover - paquet non installé
    __version__ = "0.0.0"

__all__ = ["__version__"]
