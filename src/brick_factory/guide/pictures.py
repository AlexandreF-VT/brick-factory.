"""Vignettes des projets : le modèle entier, dessiné comme dans la notice, gardé en cache."""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import TYPE_CHECKING

from brick_factory import shapes
from brick_factory.errors import NotFoundError
from brick_factory.project.store import Store, Version
from brick_factory.sources.ldraw_geometry import LDrawLibrary

if TYPE_CHECKING:
    from PIL import Image

Size = tuple[int, int]
SMALL: Size = (480, 360)
LARGE: Size = (1600, 1200)
#: Une à la fois : le dessin occupe un cœur, et la page en demande plusieurs d'un coup.
_DRAWING = threading.Lock()


def picture(
    store: Store, version: Version, library: LDrawLibrary | None, size: Size = SMALL
) -> Path:
    """PNG transparent du modèle, dessiné à la première demande."""
    mark = "" if size == SMALL else f"-{size[0]}"
    name = f"{version.project_id}-v{version.number:03d}-{version.digest[:12]}{mark}.png"
    path = store.settings.cache_dir / "vignettes" / name
    if path.is_file():
        return path
    if shapes.is_shape(store, version):
        return _kept(path, _shape(store, version, size))
    if library is None:
        raise NotFoundError("pas de vignette sans la bibliothèque LDraw")
    with _DRAWING:
        if not path.is_file():
            _draw(store, version, library, path, size)
    return path


def _draw(store: Store, version: Version, library: LDrawLibrary, path: Path, size: Size) -> None:
    import numpy as np
    from PIL import Image

    from brick_factory.instructions.meshes import MeshReader
    from brick_factory.instructions.plan import HOME
    from brick_factory.instructions.render import SS, Canvas, Item, Renderer, screen_box
    from brick_factory.instructions.structure import matrices
    from brick_factory.parts.colors import palette
    from brick_factory.sources.ldraw_geometry import OverlayLibrary

    model = store.load_model(version)
    source = OverlayLibrary(library, model.embedded) if model.embedded else library
    meshes = MeshReader(source)
    items = [
        Item(n, brick.ldraw_id, brick.color_code, matrix)
        for n, (brick, matrix) in enumerate(
            zip(model.bricks, matrices(model, library), strict=True)
        )
    ]
    low, high = screen_box(meshes, items, HOME)
    width, height = size
    extent = high - low + 2
    scale = min((width - 24) / float(extent[0]), (height - 24) / float(extent[1]))
    line = 0.7 * SS * width / SMALL[0]
    canvas = Canvas.around(
        Renderer(meshes, palette(library.root)), HOME, scale * SS, items, line=line
    )
    canvas.add(items)
    drawn = canvas.picture()
    image = Image.fromarray(np.dstack([drawn.rgb, drawn.alpha]))
    sheet = Image.new("RGBA", size, (0, 0, 0, 0))
    sheet.paste(image, ((width - image.width) // 2, (height - image.height) // 2))
    _kept(path, sheet)


def _kept(path: Path, image: Image.Image) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    image.save(draft, "PNG")
    draft.replace(path)
    return path


def four_views(store: Store, version: Version) -> Path:
    """Forme lisse vue sous quatre angles, gardée en cache."""
    name = f"{version.project_id}-v{version.number:03d}-{version.digest[:12]}-4vues.png"
    path = store.settings.cache_dir / "vignettes" / name
    return path if path.is_file() else _kept(path, shapes.preview(store, version))


def _shape(store: Store, version: Version, size: Size) -> Image.Image:
    """Forme lisse de trois quarts, sur fond transparent."""
    import numpy as np
    from PIL import Image

    from brick_factory.engine.form import face_colors
    from brick_factory.instructions.render import View, draw_surface

    solids = shapes.meshes(store, version)
    triangles = np.concatenate([np.asarray(m.triangles, dtype=float) for m in solids])
    colors = np.concatenate([face_colors(m) for m in solids]).astype(np.float32)
    view, (width, height) = View(38, 28), size
    drawn = draw_surface(triangles, colors, view, height)
    # La même surface en noir sur blanc donne le contour.
    outline = 255 - draw_surface(triangles, colors * 0, view, height).max(axis=2)
    alpha = np.where(outline > 200, 255, outline).astype(np.uint8)
    sheet = Image.new("RGBA", size, (0, 0, 0, 0))
    sheet.paste(Image.fromarray(np.dstack([drawn, alpha])), ((width - height) // 2, 0))
    return sheet
