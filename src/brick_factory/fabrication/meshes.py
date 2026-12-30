"""Maillage imprimable de chaque pièce, orienté et posé, gardé en cache."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from brick_factory import __version__
from brick_factory.config import Settings
from brick_factory.errors import BrickFactoryError
from brick_factory.geometry.fabrication import FabricationParams
from brick_factory.sources.ldraw_geometry import LDrawLibrary

if TYPE_CHECKING:
    import numpy as np


@dataclass(frozen=True, eq=False)
class PrintablePart:
    """Pièce prête à poser : centrée en X et Y, dessous à Z = 0, grand côté le long de X."""

    ldraw_id: str
    vertices: np.ndarray
    faces: np.ndarray
    size: tuple[float, float, float]
    volume_mm3: float
    supports: bool
    turned: bool
    """Imprimée dans un autre sens que celui du dessin."""
    warnings: list[str] = field(default_factory=list)


class PartMeshes:
    def __init__(
        self,
        settings: Settings,
        fab: FabricationParams,
        library: LDrawLibrary | None,
        embedded: dict[str, str] | None = None,
    ) -> None:
        self.folder = settings.cache_dir / "printable"
        self.fab, self.library, self.embedded = fab, library, embedded or {}
        self._known: dict[str, PrintablePart] = {}

    def get(self, ldraw_id: str) -> PrintablePart:
        if ldraw_id not in self._known:
            self._known[ldraw_id] = self._load(ldraw_id) or self._make(ldraw_id)
        return self._known[ldraw_id]

    def _key(self, ldraw_id: str) -> str:
        own = self.embedded if f"{ldraw_id}.dat" in self.embedded else {}
        text = json.dumps([__version__, ldraw_id, self.fab.summary(), own], sort_keys=True)
        return hashlib.sha256(text.encode()).hexdigest()[:24]

    def _load(self, ldraw_id: str) -> PrintablePart | None:
        import numpy as np

        path = self.folder / f"{self._key(ldraw_id)}.npz"
        try:
            with np.load(path, allow_pickle=False) as data:
                about = json.loads(str(data["about"]))
                about["size"] = tuple(about["size"])
                return PrintablePart(
                    vertices=data["vertices"], faces=data["faces"], ldraw_id=ldraw_id, **about
                )
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _make(self, ldraw_id: str) -> PrintablePart:
        import numpy as np

        from brick_factory.fabrication.orientation import choose_pose, turn_matrix
        from brick_factory.parts.builder import PartNotFoundError, build_part

        try:
            built = build_part(ldraw_id, self.fab, self.library)
        except (PartNotFoundError, ValueError) as error:
            raise BrickFactoryError(str(error.args[0] if error.args else error)) from error
        mesh = built.mesh
        if len(mesh.faces) == 0:
            raise BrickFactoryError(f"{ldraw_id} : pièce sans volume")
        pose = choose_pose(mesh, keep_upright=built.method == "parametric")
        vertices = np.asarray(mesh.vertices) @ turn_matrix(pose.turn).T
        size = np.ptp(vertices, axis=0)
        if size[1] > size[0]:  # quart de tour : rangées plus serrées
            vertices = vertices @ turn_z().T
        low, high = vertices.min(axis=0), vertices.max(axis=0)
        vertices = vertices - [(low[0] + high[0]) / 2, (low[1] + high[1]) / 2, low[2]]
        size = high - low
        volume = abs(float(mesh.volume)) if mesh.is_watertight else _measured_volume(mesh)
        part = PrintablePart(
            ldraw_id=ldraw_id,
            vertices=vertices.astype(np.float32),
            faces=np.asarray(mesh.faces, dtype=np.uint32),
            size=(float(size[0]), float(size[1]), float(size[2])),
            volume_mm3=volume,
            supports=pose.supports,
            turned=pose.turn[1] != 0,
            warnings=built.warnings,
        )
        self._save(part)
        return part

    def _save(self, part: PrintablePart) -> None:
        import os

        import numpy as np

        self.folder.mkdir(parents=True, exist_ok=True)
        about = {
            "size": part.size,
            "volume_mm3": part.volume_mm3,
            "supports": part.supports,
            "turned": part.turned,
            "warnings": part.warnings,
        }
        path = self.folder / f"{self._key(part.ldraw_id)}.npz"
        draft = path.with_name(f".{path.stem}.{os.getpid()}.npz")
        np.savez(draft, vertices=part.vertices, faces=part.faces, about=json.dumps(about))
        draft.replace(path)


def turn_z() -> np.ndarray:
    import numpy as np

    return np.array([[0.0, -1, 0], [1, 0, 0], [0, 0, 1]])


def _measured_volume(mesh: object) -> float:
    """Volume d'un maillage ouvert, mesuré par pas de 0,4 mm."""
    import numpy as np

    from brick_factory.geometry.voxels import solid_grid

    triangles = np.asarray(mesh.triangles)  # type: ignore[attr-defined]
    low, size = triangles.min(axis=(0, 1)), np.ptp(triangles.reshape(-1, 3), axis=0)
    cell = max(0.4, float(np.prod(size) / 6_000_000) ** (1 / 3))
    shape = [max(1, int(n)) for n in np.ceil(size / cell)]
    grid = solid_grid(
        triangles, (low[0], low[1], low[2]), (cell, cell, cell), (shape[0], shape[1], shape[2])
    )
    return float(grid.sum()) * cell**3
