"""Formes 3D lisses : un objet dessiné avec Claude, ou un fichier, avant ou sans les briques.

Une forme est une version d'un projet ``forme-…`` : ``forme.glb`` (en millimètres, Z vers le
haut) et ``forme.json`` (d'où elle vient, taille et couleur proposées). Elle a deux suites :
la mise en briques, ou l'impression telle quelle. Dans ce second cas elle suit le chemin de
toutes les impressions : plateau, découpe, validation avec le code d'Alexandre.
"""

from __future__ import annotations

import base64
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, Field

from brick_factory import __version__
from brick_factory.engine.sketch import Volume, build
from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.fabrication import build as fabrication
from brick_factory.fabrication.planning import (
    MARGIN_MM,
    SHAPE_PREFIX,
    FabricationPlan,
    Item,
    Options,
    Plate,
    pack,
)
from brick_factory.fabrication.profiles import load_printer
from brick_factory.parts.colors import resolve_color
from brick_factory.project.hashing import file_sha256
from brick_factory.project.model import BrickModel
from brick_factory.project.store import Project, Store, Version, slugify

if TYPE_CHECKING:
    import trimesh
    from PIL import Image

RECIPE_FILE = "forme.json"
MESH_FILE = "forme.glb"
TITLE = "Forme "
PREFIX = "forme-"

#: Côtés d'un cercle : l'arrondi reste lisse sur tout le plateau.
SIDES = 96
SIZE_MM = 100.0
#: Une forme n'a ni tenon ni emboîtement : couche plus épaisse et moins de matière.
LAYER_MM = 0.20
INFILL = 15
THIN_MM = 1.2
"""Trois passages de buse : en dessous, un détail casse ou disparaît."""
_CONTACT_MM2 = 25.0


class Recipe(BaseModel):
    """Contenu de ``forme.json``."""

    description: str = ""
    origin: str
    volumes: list[Volume] | None = None
    """Volumes d'origine : pour la reprendre et la corriger."""
    size_mm: tuple[float, float, float]
    """Largeur, profondeur, hauteur du dessin."""
    color: str
    """Filament proposé : une forme s'imprime d'une seule couleur."""
    scan: bool = False
    """Surface reconstruite depuis des photos : souvent ouverte."""
    thinnest_mm: float | None = None
    warnings: list[str] = Field(default_factory=list)


def name_of(project: Project) -> str:
    """Nom de la forme, sans le mot qui la range à part des modèles en briques."""
    return project.name.removeprefix(TITLE)


def project_id(name: str) -> str:
    """Identifiant du projet d'une forme, depuis son nom ou cet identifiant."""
    slug = slugify(name)
    return slug if slug.startswith(PREFIX) else slugify(TITLE + name)


def is_shape(store: Store, version: Version) -> bool:
    return (store.version_dir(version.project_id, version.number) / RECIPE_FILE).is_file()


def require_bricks(store: Store, version: Version) -> None:
    """Refuse une forme là où il faut un modèle en briques."""
    if is_shape(store, version):
        raise BrickFactoryError(
            f"« {version.project_id} » est une forme lisse, sans briques : la convertir avec "
            "model_generate(project=<autre nom>, shape=…), ou l'imprimer telle quelle avec "
            "fabrication_plan"
        )


def find(store: Store, name: str, number: int | None = None) -> Version:
    version = store.version(project_id(name), number)
    if not is_shape(store, version):
        raise NotFoundError(f"« {name} » n'est pas une forme 3D")
    return version


def recipe(store: Store, version: Version) -> Recipe:
    text = store.load_files(version, [RECIPE_FILE]).get(RECIPE_FILE)
    try:
        return Recipe.model_validate_json(text or "")
    except ValueError as error:
        raise BrickFactoryError(f"forme illisible : {version.project_id}") from error


def meshes(store: Store, version: Version) -> list[trimesh.Trimesh]:
    """Volumes colorés de la forme, en millimètres, Z vers le haut."""
    from brick_factory.engine.form import load_mesh

    path = store.version_dir(version.project_id, version.number) / MESH_FILE
    return load_mesh(path, up="z")


# --- Créer ------------------------------------------------------------------------------


def create(
    store: Store,
    name: str,
    *,
    volumes: Sequence[Volume] | None = None,
    file: Path | None = None,
    up: Literal["auto", "y", "z"] = "auto",
    size_mm: float = SIZE_MM,
    color: str | None = None,
    description: str = "",
    origin: str | None = None,
    scan: bool = False,
) -> Version:
    """Enregistre une forme, ou sa version suivante si elle existe déjà.

    ``size_mm`` : plus grande dimension. ``color`` : filament proposé pour l'imprimer.
    """
    import numpy as np
    import trimesh

    from brick_factory.engine.form import load_mesh

    if (volumes is None) == (file is None):
        raise BrickFactoryError("donner soit des volumes, soit un fichier")
    if not 5 <= size_mm <= 1000:
        raise BrickFactoryError("taille de la forme : de 5 à 1000 mm")
    if volumes is not None:
        made = build(volumes, SIDES)
        origin = origin or f"description, {len(volumes)} volumes"
        color = color or _main_color(volumes)
    else:
        assert file is not None
        made = load_mesh(file, up)
        origin, color = origin or f"fichier {file.name}", color or "gris clair"
    color = resolve_color(color).name  # refus d'une couleur inconnue
    corners = np.array([m.bounds for m in made])
    low, high = corners[:, 0].min(axis=0), corners[:, 1].max(axis=0)
    if not np.isfinite(high - low).all() or (high - low).min() <= 0:
        raise BrickFactoryError("forme vide ou plate")
    scale = size_mm / float((high - low).max())
    place = np.eye(4) * scale
    place[:3, 3] = -scale * np.array([(low[0] + high[0]) / 2, (low[1] + high[1]) / 2, low[2]])
    place[3, 3] = 1
    for mesh in made:
        mesh.apply_transform(place)
    width, depth, height = (round(float(v), 1) for v in (high - low) * scale)
    found = Recipe(
        description=description.strip(),
        origin=origin,
        volumes=list(volumes) if volumes is not None else None,
        size_mm=(width, depth, height),
        color=color,
        scan=scan,
        thinnest_mm=_thinnest(volumes or [], scale),
        warnings=_solid(made)[1],
    )
    project = _project(store, name)
    drawing = BrickModel(title=name_of(project), bricks=[])
    scene: Any = trimesh.Scene(made)
    return store.add_version(
        project.id,
        drawing,
        drawing.to_ldraw(),
        note=f"Forme 3D ({origin})",
        files={
            RECIPE_FILE: found.model_dump_json(indent=1),
            MESH_FILE: scene.export(file_type="glb"),
        },
    )


def _project(store: Store, name: str) -> Project:
    try:
        project = store.project(project_id(name))
    except NotFoundError:
        plain = name if not slugify(name).startswith(PREFIX) else name[len(PREFIX) :]
        return store.create_project(TITLE + plain)
    if project.latest and not is_shape(store, store.version(project.id)):
        raise BrickFactoryError(f"« {project.name} » est un modèle en briques : autre nom")
    return project


def _main_color(volumes: Sequence[Volume]) -> str:
    """Couleur qui occupe le plus de place."""
    room: dict[str, float] = {}
    for volume in volumes:
        if not volume.cut:
            x, y, z = volume.size
            name = resolve_color(volume.color).name
            room[name] = room.get(name, 0.0) + x * y * z
    return max(room, key=lambda name: room[name], default="gris clair")


def _thinnest(volumes: Sequence[Volume], scale: float) -> float | None:
    """Épaisseur du volume le plus mince (paroi comprise), à cette échelle."""
    found = []
    for volume in volumes:
        if volume.cut:
            continue
        found.append(min(volume.size))
        if volume.hollow:
            found.append(min(volume.size[:2]) * (1 - volume.hollow) / 2)
    return round(min(found) * scale, 2) if found else None


def _solid(made: Sequence[trimesh.Trimesh]) -> tuple[Any, list[str]]:
    """Un seul volume à imprimer, sans paroi cachée, et ce qui cloche."""
    import numpy as np
    import trimesh

    from brick_factory.engine.form import components
    from brick_factory.parts.mesh import union

    # Au millième de millimètre : deux faces posées l'une sur l'autre se rejoignent.
    clean = [trimesh.Trimesh(np.round(m.vertices, 3), m.faces, process=True) for m in made]
    try:
        whole = union(clean)
    except ValueError:
        return trimesh.util.concatenate(clean), [
            "surface ouverte ou abîmée : Bambu Studio la répare à la découpe, à vérifier sur "
            "l'aperçu du plateau"
        ]
    # Volume signé de chaque morceau : une cavité fermée compte en négatif.
    volume = np.einsum(
        "ij,ij->i", whole.triangles[:, 0], np.cross(whole.triangles[:, 1], whole.triangles[:, 2])
    )
    parts = int((np.bincount(components(whole), weights=volume) > 0).sum())
    if parts > 1:
        return whole, [
            f"{parts} morceaux séparés : ils ne tiendront pas ensemble une fois imprimés"
        ]
    return whole, []


# --- Imprimer telle quelle ----------------------------------------------------------------


def print_options(
    size_mm: float | None = None, color: str | None = None, layer_height: float | None = None
) -> Options:
    """Réglages d'une forme : ``None`` garde ce que la forme propose."""
    return Options(
        layer_height=layer_height or LAYER_MM,
        spares=False,
        infill=INFILL,
        size_mm=size_mm,
        color=color,
    )


def make_plan(
    store: Store,
    version: Version,
    options: Options | None = None,
    progress: Callable[[str, int, int], None] | None = None,
) -> FabricationPlan:
    """Pose la forme sur un plateau et écrit son 3MF. Rien n'est découpé."""
    import numpy as np

    from brick_factory.fabrication.meshes import PrintablePart
    from brick_factory.fabrication.orientation import judge
    from brick_factory.fabrication.plate_file import write_plate
    from brick_factory.geometry.fabrication import resolve

    if progress:
        progress("forme", 0, 1)
    options = options or print_options()
    about = recipe(store, version)
    drawn = max(about.size_mm)
    options = options.model_copy(
        update={
            "size_mm": options.size_mm or drawn,
            "color": options.color or about.color,
            "infill": INFILL if options.infill is None else options.infill,
        }
    )
    assert options.size_mm is not None and options.color is not None
    color = resolve_color(options.color)
    profile = fabrication.calibration_for(store, options)
    fab = profile.fabrication if profile else resolve(filament=options.filament)
    solid, warnings = _solid(meshes(store, version))
    scale = options.size_mm / drawn
    bed = load_printer(options.printer).build_volume_mm
    room = (bed.x - 2 * MARGIN_MM, bed.y - 2 * MARGIN_MM, bed.z)
    grown = (fab.xy_scale, fab.xy_scale, fab.z_scale)
    fits = min(r / (s * g) for r, s, g in zip(room, about.size_mm, grown, strict=True))
    if scale > fits:
        largest = f"{int(fits * drawn) / 10:g}".replace(".", ",")
        raise BrickFactoryError(
            f"trop grand pour l'imprimante : {largest} cm au plus pour le plus grand côté de "
            "cette forme"
        )
    solid.apply_scale([scale * g for g in grown])
    pose = judge(solid, ("x", 0))
    low, high = solid.bounds
    vertices = np.asarray(solid.vertices) - [(low[0] + high[0]) / 2, (low[1] + high[1]) / 2, low[2]]
    size = (float(high[0] - low[0]), float(high[1] - low[1]), float(high[2] - low[2]))
    title = name_of(store.project(version.project_id))
    part = PrintablePart(
        ldraw_id=SHAPE_PREFIX + version.project_id,
        vertices=vertices.astype(np.float32),
        faces=np.asarray(solid.faces, dtype=np.uint32),
        size=size,
        volume_mm3=abs(float(solid.volume)),
        supports=pose.supports,
        turned=False,
    )
    if about.thinnest_mm is not None and about.thinnest_mm * scale < THIN_MM:
        thin = f"{about.thinnest_mm * scale:.1f}".replace(".", ",")
        warnings.append(f"détail de {thin} mm d'épaisseur : trop fin, il risque de casser")
    if pose.contact_mm2 < _CONTACT_MM2:
        warnings.append("la forme touche à peine le plateau : prévoir une base plate")
    if pose.supports:
        warnings.append("des parties dans le vide demandent des supports, à retirer à la main")
    if about.volumes and len({resolve_color(v.color).code for v in about.volumes if not v.cut}) > 1:
        warnings.append(f"imprimée d'une seule couleur ({color.name}), sans celles du dessin")
    placed = pack([part.size], (bed.x, bed.y, bed.z))
    assert placed is not None  # taille vérifiée plus haut
    ((x, y),) = placed
    target = fabrication.clean_folder(store, version)
    path = target / f"{version.project_id}-v{version.number:03d}-p01-{slugify(color.name)}.3mf"
    write_plate([(part, title, x, y)], path)
    plan = FabricationPlan(
        project=version.project_id,
        version=version.number,
        digest=version.digest,
        options=options,
        plates=[
            Plate(
                number=1,
                color_code=color.code,
                color_name=color.name,
                color_value=color.value,
                supports=pose.supports,
                first_step=1,
                items=[Item(part=part.ldraw_id, name=title, x=x, y=y)],
                volume_cm3=part.volume_mm3 / 1000,
                file=str(path),
                sha256=file_sha256(path),
            )
        ],
        warnings=warnings,
        fabrication=fab,
        app=__version__,
    )
    fabrication.save(store, version, plan)
    return plan


# --- Montrer ----------------------------------------------------------------------------------


def describe(store: Store, version: Version) -> dict[str, Any]:
    """Ce que l'app et Claude affichent d'une forme."""
    from brick_factory.engine.generate import ABS_COLORS

    about = recipe(store, version)
    names = dict.fromkeys((about.color, *ABS_COLORS))
    return {
        "name": name_of(store.project(version.project_id)),
        "project": version.project_id,
        "version": version.number,
        "description": about.description,
        "origin": about.origin,
        "size_mm": about.size_mm,
        "color": about.color,
        "colors": [{"name": c, "value": resolve_color(c).value} for c in names],
        "warnings": about.warnings,
    }


def drawing(store: Store, version: Version) -> dict[str, Any]:
    """Surface colorée de la forme, pour la visionneuse."""
    import numpy as np

    from brick_factory.engine.form import face_colors

    solids = []
    for mesh in meshes(store, version):
        red, green, blue = (int(v) for v in face_colors(mesh).mean(axis=0).round())
        solids.append(
            {
                "color": f"#{red:02x}{green:02x}{blue:02x}",
                "vertices": _packed(np.asarray(mesh.vertices, dtype="<f4")),
                "faces": _packed(np.asarray(mesh.faces, dtype="<u4")),
            }
        )
    return {"solids": solids}


def _packed(values: Any) -> str:
    return base64.b64encode(values.tobytes()).decode("ascii")


def preview(store: Store, version: Version) -> Image.Image:
    """La forme sous quatre angles."""
    from brick_factory.sources.photo3d import preview as four_views

    return four_views(meshes(store, version))
