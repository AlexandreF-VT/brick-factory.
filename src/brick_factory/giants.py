"""Sets géants : une forme de 0,5 à 10 m, sa solidité une fois montée, et ses sections.

Le calcul prend une à cinq minutes : il tourne dans un autre programme (``bf giant run``). Tout
est gardé dans ``projects/_geants/<nom>/`` :

- ``demande.json`` : ce qu'Alexandre a demandé ;
- ``bilan.json`` : taille, poids, coût, armature, solidité, liste des sections ;
- ``vue.json`` : la structure en gros cubes, à tourner en 3D ;
- ``corps.npz`` : toutes les cellules, pour mettre une section en briques à la demande.

Une section est une version du projet « <nom> sections ». Elle suit le chemin habituel : notice,
plateaux, découpe, validation avec le code d'Alexandre.
"""

from __future__ import annotations

import base64
import csv
import io
import json
import shutil
import time
import zlib
from collections.abc import Callable, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from brick_factory import jobs, shapes
from brick_factory.checks import solidity
from brick_factory.config import Settings
from brick_factory.engine import giant
from brick_factory.engine.sketch import Volume, build
from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.parts.colors import palette, resolve_color
from brick_factory.project.store import Store, Version, slugify

if TYPE_CHECKING:
    import trimesh

    from brick_factory.sources.ldraw_geometry import LDrawLibrary

WISH, REPORT, VIEW, CELLS = "demande.json", "bilan.json", "vue.json", "corps.npz"
#: Cubes montrés en 3D, au plus.
_CUBES = 26_000
#: Impression : ordre de grandeur, à remplacer par nos mesures. Le set 889, petit, a donné
#: 4 g par heure à la découpe ; un plateau plein va plus vite.
GRAMS_PER_HOUR = 10.0
Tell = Callable[[str], None]


class Tree(BaseModel):
    """Arbre dessiné par le moteur."""

    model_config = ConfigDict(extra="forbid")

    spread: float = Field(0.55, ge=0.3, le=0.9)
    """Largeur du feuillage par rapport à la hauteur."""
    trunk: str = "marron"
    leaves: str = "vert"
    accent: str | None = "vert clair"
    """Seconde teinte, sur une partie du feuillage."""


class Wish(BaseModel):
    """Set géant demandé. Une seule source ; aucune : un arbre."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=60)
    height_m: float = Field(ge=giant.MIN_HEIGHT_M, le=giant.MAX_HEIGHT_M)
    tree: Tree | None = None
    project: str | None = None
    """Forme 3D, ou modèle en briques né d'une forme, à agrandir."""
    version: int | None = None
    volumes: list[Volume] | None = None
    file: str | None = None
    """Fichier 3D sur le Mac."""
    place: solidity.Place = "intérieur"
    structure: Literal["auto", "briques", "colle", "armature", "armature et colle"] = "auto"
    wall: int = Field(2, ge=2, le=6)
    """Épaisseur des parois, en tenons."""
    color: str | None = None
    """Couleur unique ; sinon celles de la forme."""


def _folder(settings: Settings, name: str) -> Path:
    slug = slugify(name)
    if not slug:
        raise BrickFactoryError("donner un nom (lettres ou chiffres)")
    return settings.projects_dir / "_geants" / slug


def _places(settings: Settings, folder: Path) -> tuple[Path, Path]:
    cache = settings.cache_dir / "geants"
    return cache / f"{folder.name}.lock", cache / f"{folder.name}.log"


def _found(settings: Settings, name: str) -> Path:
    folder = _folder(settings, name)
    if not (folder / WISH).is_file():
        known = ", ".join(row["id"] for row in listing(settings)) or "aucun"
        raise NotFoundError(f"set géant inconnu : {name} (connus : {known})")
    return folder


def _read(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise BrickFactoryError(f"fichier illisible : {path}") from error


def _write(path: Path, content: Any) -> None:
    """Remplace d'un coup : un lecteur ne voit jamais un fichier à moitié écrit."""
    fresh = path.with_suffix(".nouveau")
    fresh.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
    fresh.replace(path)


# --- Demander, suivre ------------------------------------------------------------------------


def start(store: Store, wish: Wish) -> dict[str, Any]:
    """Lance le calcul à part. Le même nom remplace le calcul précédent."""
    if sum(x is not None for x in (wish.tree, wish.project, wish.volumes, wish.file)) > 1:
        raise BrickFactoryError("donner une seule forme : arbre, projet, volumes ou fichier")
    tree = wish.tree
    for color in (wish.color, *((tree.trunk, tree.leaves, tree.accent) if tree else ())):
        if color is not None:
            resolve_color(color)
    if wish.project is not None:
        _check_source(store, wish)  # refuser tout de suite un projet sans forme
    settings = store.settings
    folder = _folder(settings, wish.name)
    lock, log = _places(settings, folder)
    if jobs.is_locked(lock):
        raise BrickFactoryError("un calcul est déjà en cours pour ce set géant")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / REPORT).unlink(missing_ok=True)
    (folder / WISH).write_text(wish.model_dump_json(exclude_none=True), encoding="utf-8")
    if not jobs.launch(["giant", "run", folder.name], lock, log, settings):
        raise BrickFactoryError("un calcul est déjà en cours pour ce set géant")
    return state(store, folder.name)


def state(store: Store, name: str) -> dict[str, Any]:
    """« running », « done » (avec le bilan) ou « failed »."""
    folder = _found(store.settings, name)
    lock, log = _places(store.settings, folder)
    running = jobs.is_locked(lock)  # avant de lire le bilan : il est écrit en dernier
    wish = _read(folder / WISH)
    about = {"id": folder.name, "name": wish["name"], "wish": wish}
    if running:
        return {**about, "status": "running", "progress": jobs.last_line(log)}
    if (folder / REPORT).is_file():
        return {**about, "status": "done", **_read(folder / REPORT), "made": _made(store, folder)}
    return {**about, "status": "failed", "error": jobs.last_line(log) or "calcul interrompu"}


def listing(settings: Settings) -> list[dict[str, Any]]:
    """Tous les sets géants, le plus récent d'abord."""
    root = settings.projects_dir / "_geants"
    found = []
    for path in sorted(root.glob(f"*/{WISH}"), key=lambda p: -p.stat().st_mtime):
        wish = _read(path)
        report = path.with_name(REPORT)
        row = {"id": path.parent.name, "name": wish["name"], "height_m": wish["height_m"]}
        if report.is_file():
            full = _read(report)
            row |= {"kg": full["kg"], "holds": full["solidity"]["holds"]}
        found.append(row)
    return found


def wait(store: Store, name: str, seconds: float) -> dict[str, Any]:
    """Attend la fin du calcul, au plus ``seconds``."""
    end = time.monotonic() + seconds
    while (found := state(store, name))["status"] == "running" and time.monotonic() < end:
        time.sleep(1)
    return found


def forget(store: Store, name: str) -> None:
    """Efface le calcul. Les sections déjà mises en briques restent dans « Mes projets »."""
    folder = _found(store.settings, name)
    lock, log = _places(store.settings, folder)
    if jobs.is_locked(lock):
        raise BrickFactoryError("le calcul tourne encore : attendre la fin")
    shutil.rmtree(folder)
    log.unlink(missing_ok=True)


def view(store: Store, name: str) -> dict[str, Any]:
    folder = _found(store.settings, name)
    if not (folder / REPORT).is_file():
        raise NotFoundError("ce set géant n'est pas encore calculé")
    found: dict[str, Any] = _read(folder / VIEW)
    return found


# --- Calculer ----------------------------------------------------------------------------------


def _check_source(store: Store, wish: Wish) -> Version:
    from brick_factory.engine.variants import origin

    assert wish.project is not None
    version = store.version(wish.project, wish.version)
    if not shapes.is_shape(store, version):
        origin(store, version)
    return version


def _meshes(store: Store, wish: Wish) -> Sequence[trimesh.Trimesh]:
    from brick_factory.engine.adjust import adjust
    from brick_factory.engine.form import load_mesh
    from brick_factory.engine.generate import source_meshes
    from brick_factory.engine.variants import origin

    if wish.project is not None:
        version = _check_source(store, wish)
        if shapes.is_shape(store, version):
            return shapes.meshes(store, version)
        first = origin(store, version)
        meshes, options = source_meshes(store, first.source, first.options)
        return adjust(meshes, options.turn, options.stretch, options.trim)[0]
    if wish.volumes is not None:
        return build(wish.volumes)
    if wish.file is not None:
        return load_mesh(Path(wish.file))
    tree = wish.tree or Tree()
    return build(giant.tree(wish.height_m, **tree.model_dump()))


def _candidates(wish: Wish) -> list[solidity.Structure]:
    if wish.structure != "auto":
        return [wish.structure]
    framed: list[solidity.Structure] = ["armature", "armature et colle"]
    return framed if wish.height_m > solidity.FRAME_ABOVE_M else ["briques", "colle", *framed]


def run(store: Store, name: str, tell: Tell = lambda _: None) -> dict[str, Any]:
    """Fait le calcul demandé, du montage le plus simple au plus solide, jusqu'au premier qui
    tient. Si aucun ne tient, garde le meilleur et dit pourquoi."""
    import numpy as np

    folder = _found(store.settings, name)
    try:
        wish = Wish.model_validate_json((folder / WISH).read_text(encoding="utf-8"))
    except ValidationError as error:
        raise BrickFactoryError("demande illisible : la refaire") from error
    tell("Mesure de la forme")
    meshes = _meshes(store, wish)
    body: giant.Body | None = None
    best: tuple[giant.Body, solidity.Solidity, solidity.Blocks, np.ndarray] | None = None
    for structure in _candidates(wish):
        frame = structure.startswith("armature")
        if body is None or frame != (body.mast is not None):
            tell("Parois, sections et place de l'armature" if frame else "Parois et sections")
            body = giant.build_body(
                meshes, wish.height_m, wall=wish.wall, frame=frame, color=wish.color
            )
        if frame and body.mast is None:
            if best is None:
                raise BrickFactoryError(
                    "pas de place pour un mât à l'intérieur : la forme est trop fine à cette "
                    "hauteur, ou creuse. Épaissir le pied ou augmenter la hauteur"
                )
            break
        tell(f"Solidité : {ABOUT[structure]}")
        found, blocks, efforts = solidity.assess(body, structure, wish.place)
        if best is None or found.holds or _rank(found) < _rank(best[1]):
            best = body, found, blocks, efforts
        if found.holds:
            break
    assert best is not None
    body, found, blocks, efforts = best
    tell("Bilan")
    report = _report(store, body, found)
    _save_body(folder / CELLS, body)
    _write(folder / VIEW, _view(body, blocks.owner, efforts))
    _write(folder / REPORT, report)
    return report


ABOUT = {
    "briques": "briques emboîtées",
    "colle": "briques collées",
    "armature": "briques emboîtées sur une armature en acier",
    "armature et colle": "briques collées sur une armature en acier",
}


def _rank(found: solidity.Solidity) -> tuple[int, float]:
    return len(found.problems), found.load if found.load is not None else 1e9


def _report(store: Store, body: giant.Body, found: solidity.Solidity) -> dict[str, Any]:
    import numpy as np

    from brick_factory.project.costs import Pricing

    sizes = np.bincount(body.section)
    storeys = np.zeros(body.sections, dtype=int)
    storeys[body.section] = body.cells[:, 2] // giant.STOREY
    middle = [np.bincount(body.section, body.cells[:, k]) / sizes for k in range(2)]
    cm = giant.CELL[0] / 10
    # Une brique cachée prend la couleur la plus employée.
    counts = np.bincount(body.tint[body.tint >= 0], minlength=len(body.colors))
    grams = counts.astype(float)
    grams[int(counts.argmax())] += len(body.cells) - counts.sum()
    grams *= giant.CELL_G
    pricing = Pricing(store)
    hours = body.weight_kg * 1000 / GRAMS_PER_HOUR
    filament = sum(
        float(g) / 1000 * pricing.per_kg(c.code) for g, c in zip(grams, body.colors, strict=True)
    )
    power = hours * pricing.preferences.watts / 1000 * pricing.preferences.kwh_price
    solid = asdict(found)
    return {
        "size_m": body.size_m,
        "kg": round(body.weight_kg, 1),
        "pieces": body.pieces,
        "storeys": int(storeys.max()) + 1,
        "sections": [
            {
                "number": n + 1,
                "storey": int(storeys[n]) + 1,
                "kg": round(float(sizes[n]) * giant.CELL_G / 1000, 2),
                "pieces": max(1, round(float(sizes[n]) / giant.CELLS_PER_PIECE)),
                "at_cm": [
                    round((float(middle[k][n]) + 0.5 - body.size[k] / 2) * cm) for k in range(2)
                ],
            }
            for n in range(body.sections)
        ],
        "colors": [
            {"name": c.name, "value": c.value, "kg": round(float(g) / 1000, 1)}
            for g, c in zip(grams, body.colors, strict=True)
        ],
        "cost": {"filament": round(filament), "electricity": round(power)},
        "print_days": round(hours / 24),
        "solidity": solid,
        "about": ABOUT[found.structure],
        "warnings": body.warnings,
    }


# --- Vue 3D --------------------------------------------------------------------------------------


def _view(body: giant.Body, owner: Any, efforts: Any) -> dict[str, Any]:
    """Structure en cubes : position, couleur, étage et effort. Unités : mètres, Z vers le haut."""
    import numpy as np
    from scipy.spatial import cKDTree

    for across, up in ((2, 2), (3, 3), (4, 3), (5, 4), (6, 4), (8, 6), (10, 6), (14, 12), (20, 12)):
        step = np.array([across, across, up])
        small = body.cells // step
        shape = np.array(body.size) // step + 1
        flat = (small[:, 0] * shape[1] + small[:, 1]).astype(np.int64) * shape[2] + small[:, 2]
        keys, cube = np.unique(flat, return_inverse=True)
        if len(keys) <= _CUBES:
            break
    cube = cube.reshape(-1)
    shown = body.tint >= 0
    votes = np.zeros((len(keys), len(body.colors)), dtype=np.int32)
    np.add.at(votes, (cube[shown], body.tint[shown]), 1)
    shade = votes.argmax(axis=1)
    load = np.zeros(len(keys))
    np.maximum.at(load, cube, efforts[owner])
    place = np.stack(
        [keys // shape[2] // shape[1], keys // shape[2] % shape[1], keys % shape[2]], 1
    )
    # Un cube caché peut se voir une fois la forme ouverte : la couleur du plus proche visible.
    hidden = votes.sum(axis=1) == 0
    if hidden.any() and not hidden.all():
        nearest = cKDTree(place[~hidden]).query(place[hidden])[1]
        shade[hidden] = shade[~hidden][nearest]

    def packed(values: Any, kind: str) -> str:
        return base64.b64encode(np.asarray(values).astype(kind).tobytes()).decode()

    size = np.array(giant.CELL) / 1000
    mast = body.mast
    return {
        "cube_m": (step * size).round(5).tolist(),
        "size_m": (np.array(body.size) * size).round(4).tolist(),
        "places": packed(place, "<u2"),
        "colors": packed(shade, "u1"),
        "loads": packed(np.clip(load * 200, 0, 255), "u1"),
        "palette": [c.value for c in body.colors],
        "cubes_per_storey": giant.STOREY / up,
        "frame": None
        if mast is None
        else {
            "mast": [round((mast.x + 0.5) * size[0], 4), round((mast.y + 0.5) * size[1], 4)],
            "top": round(mast.top * size[2], 3),
            "arms": [
                {
                    "z": round((a.level + 0.5) * size[2], 3),
                    "angle": round(a.angle, 1),
                    "length": round(a.length_mm / 1000, 3),
                    "rods": [
                        [round((v + 0.5) * s, 3) for v, s in zip(rod, size, strict=True)]
                        for rod in a.rods
                    ],
                }
                for a in mast.arms
            ],
        },
    }


# --- Sections ------------------------------------------------------------------------------------


def _save_body(path: Path, body: giant.Body) -> None:
    import numpy as np

    fresh = path.with_suffix(".nouveau.npz")
    np.savez_compressed(
        fresh,
        size=np.array(body.size),
        cells=body.cells.astype(np.int16),
        tint=body.tint,
        section=body.section,
        colors=np.array([c.code for c in body.colors]),
        wall=np.array(body.wall),
    )
    fresh.replace(path)


def _load_body(path: Path) -> giant.Body:
    import numpy as np

    known = palette()
    with np.load(path, allow_pickle=False) as kept:
        size = tuple(int(n) for n in kept["size"])
        return giant.Body(
            size=(size[0], size[1], size[2]),
            cells=kept["cells"].astype(np.int32),
            tint=kept["tint"],
            section=kept["section"],
            colors=[known[int(c)] for c in kept["colors"]],
            wall=int(kept["wall"]),
            frontage=(np.zeros(0), np.zeros(0)),
        )


def _stamp(folder: Path) -> int:
    """Reconnaît un calcul à son contenu : survit à une sauvegarde restaurée."""
    return zlib.crc32((folder / REPORT).read_bytes())


def _made(store: Store, folder: Path) -> dict[str, dict[str, Any]]:
    """Sections déjà en briques, pour ce calcul : numéro → version."""
    path = folder / "sections.json"
    if not path.is_file():
        return {}
    kept = _read(path)
    try:
        project = store.project(kept["project"])
        known = {v.number: v for v in store.versions(project.id)}
    except NotFoundError:  # projet mis à la corbeille
        return {}
    if kept["stamp"] != _stamp(folder):
        return {}
    return {
        number: {"project": project.id, "version": version, "pieces": known[version].bricks}
        for number, version in kept["versions"].items()
        if version in known
    }


def make_section(
    store: Store, name: str, number: int, library: LDrawLibrary | None = None
) -> tuple[Version, list[str]]:
    """Met une section en briques, ou redonne sa version si elle existe déjà."""
    from brick_factory.project.model import place

    folder = _found(store.settings, name)
    found = state(store, name)
    if found["status"] != "done":
        raise BrickFactoryError("ce set géant n'est pas encore calculé")
    made = found["made"]
    if str(number) in made:
        known = made[str(number)]
        return store.version(known["project"], known["version"]), []
    bricks, notes = giant.section_bricks(_load_body(folder / CELLS), number)
    title = f"{found['name']} sections"
    try:
        project = store.project(title)
    except NotFoundError:
        project = store.create_project(title)
    about = found["sections"][number - 1]
    model = place(
        f"{found['name']}, section {number}", bricks, library, library.root if library else None
    )
    note = f"Section {number} sur {len(found['sections'])}, étage {about['storey']}"
    version = store.add_version(project.id, model, model.to_ldraw(library), note)
    versions = {n: one["version"] for n, one in made.items()} | {str(number): version.number}
    _write(
        folder / "sections.json",
        {
            "project": project.id,
            "stamp": _stamp(folder),
            "versions": versions,
        },
    )
    return version, notes


def plan_csv(store: Store, name: str) -> str:
    """Plan de montage pour un tableur : sections, puis bras de l'armature, de bas en haut."""
    found = state(store, name)
    if found["status"] != "done":
        raise BrickFactoryError("ce set géant n'est pas encore calculé")
    out = io.StringIO()
    write = csv.writer(out, delimiter=";", lineterminator="\r\n").writerow

    def number(value: float) -> str:
        return f"{value:g}".replace(".", ",")

    write(["Section", "Étage", "Poids (kg)", "Pièces (environ)", "Du centre vers la droite (cm)",
           "Du centre vers le fond (cm)"])  # fmt: skip
    for one in found["sections"]:
        write([one["number"], one["storey"], number(one["kg"]), one["pieces"], *one["at_cm"]])
    frame = found["solidity"]["frame"]
    if frame:
        write([])
        write(["Mât", frame["mast"], f"{number(frame['mast_m'])} m"])
        write(["Hauteur du bras (m)", "Direction (degrés)", "Longueur (cm)", "Tube",
               "Tiges : distance au mât / hauteur (cm)"])  # fmt: skip
        for cut in frame["cuts"]:
            rods = ", ".join(f"{number(a)} / {number(b)}" for a, b in cut["rods"])
            write([number(cut["height_m"]), number(cut["angle"]), number(cut["length_cm"]),
                   cut["tube"], rods])  # fmt: skip
    return "\ufeff" + out.getvalue()
