"""Notice au format LDraw : sous-modèles, étapes (``STEP``) et changements de vue (``ROTSTEP``).

Le fichier s'ouvre dans LPub3D, LeoCAD ou Studio, pour retoucher la mise en page à la main.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from brick_factory.instructions.plan import HOME, Plan, Scene, Section, Step, frame_of
from brick_factory.parts.placement import Transform, transform_line

if TYPE_CHECKING:
    import numpy as np


def to_mpd(scene: Scene, plan: Plan, paper: tuple[float, float]) -> str:
    """``paper`` : taille de page en pouces, pour LPub3D."""
    names = {
        s: f"sous-ensemble-{section.letter.lower()}.ldr"
        for s, section in enumerate(plan.sections)
        if section.letter
    }
    title = " ".join(scene.model.title.split())
    lines = [
        "0 FILE notice.ldr",
        f"0 {title}",
        "0 Name: notice.ldr",
        "0 Author: Brick Factory",
        f"0 !LPUB PAGE SIZE GLOBAL {paper[0]:.4f} {paper[1]:.4f}",
        "0 !LPUB PAGE ORIENTATION GLOBAL LANDSCAPE",
    ]
    for section in plan.sections:
        if not section.letter:
            lines += _steps(scene, plan, section, names)
    for s, name in names.items():
        section = plan.sections[s]
        lines += [
            f"0 FILE {name}",
            f"0 {section.name}",
            f"0 Name: {name}",
            "0 Author: Brick Factory",
            *_steps(scene, plan, section, names),
        ]
    for name, text in scene.model.embedded.items():
        lines += [f"0 FILE {name}", text.strip()]
    return "\n".join(lines) + "\n"


def _steps(scene: Scene, plan: Plan, section: Section, names: dict[int, str]) -> list[str]:
    import numpy as np

    inverse = np.linalg.inv(frame_of(section))
    lines: list[str] = []
    turned = False
    for step in section.steps:
        for piece in step.pieces:
            brick = scene.model.bricks[piece]
            matrix = inverse @ scene.matrices[piece]
            lines.append(transform_line(f"{brick.ldraw_id}.dat", brick.color_code, _ldraw(matrix)))
        if step.section is not None:
            for placed in sub_frames(scene, plan, step):
                lines.append(transform_line(names[step.section], 16, _ldraw(inverse @ placed)))
        lines.append(_end(step, turned))
        turned = step.view != HOME
    return lines


def sub_frames(scene: Scene, plan: Plan, step: Step) -> list[np.ndarray]:
    """Position dans le modèle de chaque exemplaire du sous-ensemble posé."""
    import numpy as np

    if step.section is None:
        return []
    first = frame_of(plan.sections[step.section])
    start = np.linalg.inv(scene.matrices[step.subs[0][0]]) @ first
    return [scene.matrices[sub[0]] @ start for sub in step.subs]


def _end(step: Step, turned: bool) -> str:
    """Fin d'étape. Une vue tournée dure jusqu'à ``ROTSTEP END`` : ``STEP`` ne suffit pas."""
    if step.view == HOME:
        return "0 ROTSTEP END" if turned else "0 STEP"
    # Notre œil tourne autour du modèle ; LDraw tourne le modèle, en sens inverse.
    turn = round(HOME.azimuth - step.azimuth) % 360
    flip = 180 if step.elevation < 0 else 0
    return f"0 ROTSTEP 0 {turn} {flip} REL"


def _ldraw(matrix: np.ndarray) -> Transform:
    """Du repère redressé (Z vers le haut) à celui de LDraw (Y vers le bas)."""
    import numpy as np

    flip = np.array([[1.0, 0, 0], [0, 0, 1], [0, -1, 0]])
    turn = flip.T @ matrix[:3, :3] @ flip
    x, y, z = (flip.T @ matrix[:3, 3]).tolist()
    a, b, c, d, e, f, g, h, i = turn.ravel().tolist()
    return (x, y, z, a, b, c, d, e, f, g, h, i)
