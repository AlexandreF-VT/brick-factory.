"""Contrôles automatiques d'un maillage de pièce : fermé, orienté, cotes attendues."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import trimesh

#: Écart toléré sur l'encombrement (mm) : la tessellation et les chanfreins
#: ne doivent pas déplacer une cote extérieure de plus de ça.
BBOX_TOLERANCE = 0.02


@dataclass
class MeshReport:
    """Résultat des contrôles d'un maillage."""

    watertight: bool
    winding_consistent: bool
    volume_mm3: float
    extents_mm: tuple[float, float, float]
    triangles: int
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["ok"] = self.ok
        return data


def check_mesh(
    mesh: trimesh.Trimesh,
    expected_extents: tuple[float, float, float] | None = None,
    tolerance: float = BBOX_TOLERANCE,
) -> MeshReport:
    """Vérifie qu'un maillage est imprimable et a l'encombrement attendu."""
    extents = tuple(round(float(v), 4) for v in mesh.extents)
    report = MeshReport(
        watertight=bool(mesh.is_watertight),
        winding_consistent=bool(mesh.is_winding_consistent),
        volume_mm3=round(float(mesh.volume), 3),
        extents_mm=(extents[0], extents[1], extents[2]),
        triangles=len(mesh.faces),
    )
    if not report.watertight:
        report.problems.append("maillage non fermé")
    if not report.winding_consistent:
        report.problems.append("orientation des faces incohérente")
    if report.volume_mm3 <= 0:
        report.problems.append("volume nul ou négatif")
    if expected_extents is not None:
        for axis, got, want in zip("XYZ", report.extents_mm, expected_extents, strict=True):
            if abs(got - want) > tolerance:
                report.problems.append(f"encombrement {axis} : {got:.3f} mm au lieu de {want:.3f}")
    return report
