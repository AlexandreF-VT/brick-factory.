"""Parcours « Nouveau projet » : d'un set, d'une photo ou d'une idée aux plateaux découpés.

Une idée passe d'abord par une forme 3D lisse (``shapes.py``), dessinée avec Claude. Elle est
ensuite mise en briques, ou imprimée telle quelle (``goal="shape"``).

Un parcours enchaîne les étapes déjà offertes par le moteur, dans un programme à part
(``bf guide run``) : fermer l'app ne l'arrête pas. Il s'interrompt quand Alexandre doit
regarder (l'objet tiré d'une photo, le modèle en briques) ou quand Claude doit dessiner. Tout
est écrit dans ``projects/_parcours/<id>/``.
"""

from __future__ import annotations

import os
import re
import shutil
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from brick_factory import doctor, shapes
from brick_factory.config import Settings, find_tool
from brick_factory.errors import BrickFactoryError, NoModelError, NotFoundError
from brick_factory.jobs import is_locked, last_line, launch
from brick_factory.parts.colors import resolve_color
from brick_factory.project.store import Store, Version, slugify
from brick_factory.sources.ldraw_geometry import LDrawLibrary, open_library

Source = Literal["set", "photo", "file", "idea", "shape", "project"]
Goal = Literal["bricks", "shape"]
State = Literal["todo", "running", "waiting", "done", "skipped", "failed"]
Key = Literal["object", "model", "notice", "plates", "slice"]
Action = Literal["next", "redo", "retry"]

RECORD = "parcours.json"
_LOCK = "verrou"
_LOG = "parcours.log"
_FILES = "fichiers"

PHOTO_TYPES = (".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif")
SHAPE_TYPES = (".glb", ".gltf", ".stl", ".obj", ".ply", ".off", ".3mf")
SET_TYPES = (".io", ".ldr", ".mpd")

_FINISH: tuple[Key, ...] = ("notice", "plates", "slice")
_KEYS: dict[str, tuple[Key, ...]] = {
    "set": ("model", *_FINISH),
    "photo": ("object", "model", *_FINISH),
    "file": ("model", *_FINISH),
    "idea": ("object", "model", *_FINISH),
    "shape": ("model", *_FINISH),
    "project": _FINISH,
}
#: Sans briques : ni modèle à monter, ni notice.
_PRINT: tuple[Key, ...] = ("plates", "slice")


def _keys(source: Source, goal: Goal) -> tuple[Key, ...]:
    if goal == "bricks":
        return _KEYS[source]
    return _PRINT if source == "project" else ("object", *_PRINT)


class Step(BaseModel):
    key: Key
    state: State = "todo"
    detail: str = ""
    """Avancement, résultat, ou raison de l'échec."""
    done: int = 0
    total: int = 0


class Journey(BaseModel):
    id: str
    source: Source
    title: str
    """Nom du projet à créer, numéro du set, ou projet existant à finir de préparer."""
    goal: Goal = "bricks"
    """``shape`` : imprimer la forme lisse, sans passer aux briques."""
    shape: str | None = None
    """Projet de la forme lisse dont part ce parcours."""
    size_mm: float | None = Field(None, ge=5, le=1000)
    color: str | None = None
    layer_height: float | None = None
    """Choix d'impression d'une forme ; vide : ce qu'elle propose."""
    text: str = ""
    """Description de l'idée."""
    files: list[str] = Field(default_factory=list)
    size: int = Field(24, ge=4, le=100)
    """Plus grande dimension en tenons, pour une photo ou un fichier 3D."""
    lying: bool = False
    """Objet sorti couché : prendre l'autre axe comme verticale."""
    seed: int = 0
    """Variante demandée au service photo."""
    created_at: str = ""
    project: str | None = None
    version: int | None = None
    steps: list[Step] = Field(default_factory=list)

    @property
    def owner(self) -> str | None:
        """Projet que ce parcours prépare : la forme, tant que les briques n'existent pas."""
        return self.project or self.shape

    @property
    def current(self) -> Step | None:
        """Première étape qui n'est pas passée."""
        return next((s for s in self.steps if s.state not in ("done", "skipped")), None)

    def step(self, key: Key) -> Step:
        return next(s for s in self.steps if s.key == key)


# --- Fichiers ------------------------------------------------------------------------------


def root(settings: Settings) -> Path:
    return settings.projects_dir / "_parcours"


def _folder(settings: Settings, journey: str) -> Path:
    if not re.fullmatch(r"[a-z0-9-]+", journey):
        raise NotFoundError(f"parcours inconnu : {journey}")
    return root(settings) / journey


def _save(settings: Settings, journey: Journey) -> None:
    path = _folder(settings, journey.id) / RECORD
    draft = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    draft.write_text(journey.model_dump_json(indent=1), encoding="utf-8")
    draft.replace(path)


def _read(settings: Settings, journey: str) -> Journey:
    try:
        text = (_folder(settings, journey) / RECORD).read_text(encoding="utf-8")
        return Journey.model_validate_json(text)
    except (OSError, ValueError) as error:
        raise NotFoundError(f"parcours inconnu : {journey}") from error


def is_running(settings: Settings, journey: str) -> bool:
    return is_locked(_folder(settings, journey) / _LOCK)


def load(settings: Settings, journey: str) -> Journey:
    """Parcours tel qu'il est maintenant : interrompu, ou modèle arrivé de Claude."""
    # Le verrou d'abord : un parcours qui finit entre les deux lectures est lu fini.
    running = is_running(settings, journey)
    found = _read(settings, journey)
    step = found.current
    if step is not None and step.state in ("running", "todo") and not running:
        step.state = "failed"
        step.detail = "Interrompu avant la fin (Mac éteint ou redémarré)."
        crash = last_line(_folder(settings, journey) / _LOG)
        if crash:
            step.detail = f"Arrêt inattendu : {crash}"
    return found


def listing(settings: Settings) -> list[Journey]:
    """Parcours, le plus récent d'abord."""
    found = []
    for path in root(settings).glob(f"*/{RECORD}"):
        try:
            found.append(load(settings, path.parent.name))
        except NotFoundError:
            continue
    return sorted(found, key=lambda j: j.created_at, reverse=True)


def describe(settings: Settings, journey: Journey) -> dict[str, Any]:
    """Pour l'app : le parcours, et ce qu'il attend d'Alexandre."""
    step = journey.current
    ask = None
    if step is not None and step.state == "waiting":
        ask = "object" if step.key == "object" else "model"
        if ask == "object" and journey.shape and _drawn(settings, journey) is None:
            ask = "claude"
    drawn = _drawn(settings, journey) if ask == "object" else None
    return {
        **journey.model_dump(exclude={"files", "seed"}),
        "photos": len(journey.files) if journey.source == "photo" else 0,
        "state": step.state if step else "done",
        "ask": ask,
        "request": claude_request(journey) if ask == "claude" else None,
        "drawing": shapes.describe(Store(settings), drawn) if drawn else None,
    }


def forget(settings: Settings, journey: str) -> None:
    """Retire le parcours et ses copies de fichiers. Le projet créé reste."""
    _read(settings, journey)
    if is_running(settings, journey):
        raise BrickFactoryError("ce parcours est en cours : attendre la fin pour le retirer")
    shutil.rmtree(_folder(settings, journey))


def object_preview(settings: Settings, journey: str) -> Path:
    """Aperçu de l'objet tiré des photos ou dessiné, sous quatre angles."""
    from brick_factory.guide.pictures import four_views
    from brick_factory.sources import photo3d

    found = _read(settings, journey)
    if (drawn := _drawn(settings, found)) is not None:
        return four_views(Store(settings), drawn)
    _, folder = photo3d.load(settings, _photo_name(found))
    return folder / photo3d.PREVIEW


# --- Départ ---------------------------------------------------------------------------------


def create(
    settings: Settings,
    source: Source,
    title: str,
    *,
    text: str = "",
    size: int = 24,
    files: Sequence[tuple[str, bytes]] = (),
    goal: Goal = "bricks",
    size_mm: float | None = None,
    color: str | None = None,
    layer_height: float | None = None,
) -> Journey:
    """Enregistre un parcours et le lance. ``files`` : nom et contenu, dans l'ordre."""
    title, text = " ".join(title.split()), text.strip()
    _check_files(source, [name for name, _ in files])
    if source == "set":
        from brick_factory.sources.rebrickable_catalog import set_number

        title = set_number(title)
    if goal == "shape" and source not in ("idea", "file", "project"):
        raise BrickFactoryError("imprimer sans briques : partir d'une idée ou d'un fichier 3D")
    store = Store(settings)
    known = shape = None
    if source == "project":
        known = store.version(title)
        title = store.project(known.project_id).name
        if any(
            j.project == known.project_id and is_running(settings, j.id) for j in listing(settings)
        ):
            raise BrickFactoryError("ce projet est déjà en préparation")
        if shapes.is_shape(store, known):
            goal, title = "shape", shapes.name_of(store.project(known.project_id))
        elif goal == "shape":
            raise BrickFactoryError("ce projet est en briques : ses plateaux se préparent sans")
    if source == "shape":
        drawn = shapes.find(store, title)
        shape, title = drawn.project_id, shapes.name_of(store.project(drawn.project_id))
    slug = slugify(title)
    if not slug:
        raise BrickFactoryError("donner un nom au projet (lettres ou chiffres)")
    if source == "idea" and not text:
        raise BrickFactoryError("décrire l'objet à construire, même en une phrase")
    if source == "idea" or (source == "file" and goal == "shape"):
        shape = shapes.project_id(title)
    taken = {name for p in store.projects() for name in (p.id, slugify(p.name))}
    if (source in ("photo", "file", "idea") and goal == "bricks" and slug in taken) or (
        source != "shape" and shape in taken
    ):
        raise BrickFactoryError(f"un projet « {title} » existe déjà : choisir un autre nom")

    now = datetime.now(UTC)
    journey = Journey(
        id=f"{now:%Y%m%d-%H%M%S}-{slug[:30].strip('-')}",
        source=source,
        title=title,
        text=text,
        size=size,
        goal=goal,
        shape=shape,
        size_mm=size_mm,
        color=resolve_color(color).name if color else None,
        layer_height=_layer(layer_height),
        created_at=now.isoformat(timespec="seconds"),
        project=known.project_id if known else None,
        version=known.number if known else None,
        steps=[Step(key=key) for key in _keys(source, goal)],
    )
    folder = _folder(settings, journey.id)
    try:
        (folder / _FILES).mkdir(parents=True)
    except FileExistsError as error:
        raise BrickFactoryError("ce projet vient déjà d'être lancé") from error
    for number, (name, content) in enumerate(files, start=1):
        path = Path(name)
        kept = f"{number:02d}-{slugify(path.stem) or 'fichier'}{path.suffix.lower()}"
        (folder / _FILES / kept).write_bytes(content)
        journey.files.append(kept)
    if source == "idea":
        journey.steps[0].state = "waiting"
        _save(settings, journey)
        return journey
    _save(settings, journey)
    _launch(settings, journey)
    return journey


def _check_files(source: Source, names: Sequence[str]) -> None:
    from brick_factory.sources.photos import MAX_PHOTOS

    allowed = {"set": SET_TYPES, "photo": PHOTO_TYPES, "file": SHAPE_TYPES}.get(source, ())
    for name in names:
        if Path(name).suffix.lower() not in allowed:
            accepted = ", ".join(allowed) or "aucun"
            raise BrickFactoryError(f"« {name} » : format non lu ici (formats : {accepted})")
    most = MAX_PHOTOS if source == "photo" else 1
    if len(names) > most:
        raise BrickFactoryError(f"{most} fichier(s) au plus")
    if source in ("photo", "file") and not names:
        raise BrickFactoryError("ajouter une photo" if source == "photo" else "ajouter un fichier")


def claude_request(journey: Journey) -> str:
    """Demande à coller dans Claude : lui seul sait passer d'une phrase à une forme."""
    after = (
        "imprimée telle quelle, d'une seule couleur, sans briques"
        if journey.goal == "shape"
        else "transformée en briques"
    )
    return (
        f"Avec Brick Factory, dessine cette idée en 3D : {journey.text}\n\n"
        "Pose-moi d'abord tes questions, par petits groupes et avec une proposition pour "
        "chacune, jusqu'à pouvoir la dessiner avec exactitude : usage, dimensions, proportions, "
        "couleurs, détails qui comptent. Résume ce que tu as compris et attends mon accord.\n\n"
        f"Dessine-la ensuite avec shape_build, sous le nom exact « {journey.title} ». Compare "
        "l'aperçu à notre résumé, corrige, puis montre-la-moi avec preview_open. "
        f"Elle sera {after} : arrête-toi à la forme, l'app Brick Factory fait la suite."
    )


def _layer(height: float | None) -> float | None:
    from brick_factory.fabrication.presets import process_name
    from brick_factory.fabrication.profiles import load_printer

    if height is not None:
        process_name(load_printer("bambu_x2d"), height)  # refus immédiat si non prévue
    return height


def advance(
    settings: Settings,
    journey: str,
    action: Action,
    *,
    size: int | None = None,
    stand_up: bool = False,
    size_mm: float | None = None,
    color: str | None = None,
    layer_height: float | None = None,
) -> Journey:
    """Réponse d'Alexandre : continuer, refaire l'étape autrement, ou réessayer."""
    found = load(settings, journey)
    step = found.current
    if step is None:
        raise BrickFactoryError("ce parcours est terminé")
    if step.state != {"next": "waiting", "redo": "waiting", "retry": "failed"}[action]:
        raise BrickFactoryError("cette étape n'attend pas de réponse")
    if color:
        found.color = resolve_color(color).name
    found.size_mm = size_mm or found.size_mm
    found.layer_height = _layer(layer_height) or found.layer_height
    if action == "next":
        if step.key == "object" and found.shape:
            drawn = _drawn(settings, found)
            if drawn is None:
                raise BrickFactoryError("Claude n'a pas encore dessiné la forme")
            if found.goal == "shape":
                found.project, found.version = drawn.project_id, drawn.number
            step.detail = _size(drawn, Store(settings))
        if step.key == "model":
            version = _built(settings, found)
            assert version is not None  # le modèle vient d'être construit à cette étape
            # Claude a pu corriger le modèle pendant l'attente.
            found.version, step.detail = version.number, _pieces(version.bricks)
        step.state = "done"
    else:
        if action == "redo":
            if step.key == "object" and found.source == "idea":
                raise BrickFactoryError("demander la correction à Claude")
            if step.key == "object":
                found.seed += 1
        if size is not None:
            found.size = Journey.model_validate({**found.model_dump(), "size": size}).size
        found.lying ^= stand_up
        step.state, step.detail = "todo", ""
    _save(settings, found)
    _launch(settings, found)
    return found


def _launch(settings: Settings, journey: Journey) -> None:
    folder = _folder(settings, journey.id)
    # Un programme qui vient de poser sa question met un instant à s'arrêter.
    deadline = time.monotonic() + 5
    while not launch(["guide", "run", journey.id], folder / _LOCK, folder / _LOG, settings):
        if time.monotonic() > deadline:
            raise BrickFactoryError("ce parcours est déjà en cours")
        time.sleep(0.1)


# --- Déroulé (dans le programme à part) -------------------------------------------------------

Tell = Callable[..., None]


def run(settings: Settings, journey: str) -> Journey:
    """Enchaîne les étapes jusqu'à une question, un échec ou la fin."""
    found = _read(settings, journey)
    work = _Work(settings, found)
    while (step := found.current) is not None:
        step.state, step.detail, step.done, step.total = "running", "", 0, 0
        _save(settings, found)

        def tell(detail: str, done: int = 0, total: int = 0, step: Step = step) -> None:
            if (detail, done, total) != (step.detail, step.done, step.total):
                step.detail, step.done, step.total = detail, done, total
                _save(settings, found)

        try:
            step.state, step.detail = getattr(work, step.key)(tell)
        except (BrickFactoryError, OSError, ValueError) as error:
            step.state, step.detail = "failed", _sentence(str(error))
        step.done = step.total = 0
        _save(settings, found)
        if step.state in ("waiting", "failed"):
            break
    return found


Outcome = tuple[State, str]


class _Work:
    """Une méthode par étape : elle rend l'état d'arrivée et une phrase."""

    def __init__(self, settings: Settings, journey: Journey) -> None:
        self.settings = settings
        self.journey = journey
        self.store = Store(settings)
        path = doctor.ldraw_root(settings)
        self.library: LDrawLibrary | None = open_library(path) if path else None

    def _version(self) -> Version:
        assert self.journey.project is not None
        return self.store.version(self.journey.project, self.journey.version)

    def _files(self) -> list[Path]:
        folder = _folder(self.settings, self.journey.id) / _FILES
        return [folder / name for name in self.journey.files]

    def object(self, tell: Tell) -> Outcome:
        from brick_factory.sources import photo3d

        if self.journey.shape:
            return self._shape(tell)
        name = _photo_name(self.journey)
        tell("envoi des photos")
        if not photo3d.is_running(self.settings, name):
            request = photo3d.Request(photos=self._files(), seed=self.journey.seed)
            photo3d.start(self.settings, name, request)
        while (state := photo3d.status(self.settings, name, 1.0))["status"] == "running":
            tell(state["now"])
        if state["status"] != "ready":
            raise BrickFactoryError(state.get("error", "le service n'a rien rendu"))
        return "waiting", ""

    def _shape(self, tell: Tell) -> Outcome:
        """Fichier 3D à imprimer tel quel."""
        from brick_factory.engine.form import natural_up

        tell("lecture du fichier")
        path = self._files()[0]
        up = natural_up(path)
        if self.journey.lying:
            up = "z" if up == "y" else "y"
        drawn = shapes.create(self.store, self.journey.title, file=path, up=up)
        return "waiting", _size(drawn, self.store)

    def model(self, tell: Tell) -> Outcome:
        if self.journey.source == "set":
            return self._set_model(tell)
        from brick_factory.checks.report import check_version
        from brick_factory.engine.form import natural_up
        from brick_factory.engine.generate import Options, generate_version
        from brick_factory.sources import photo3d

        photo = self.journey.source == "photo"
        drawn = _drawn(self.settings, self.journey)
        path: Path | None = None
        if drawn is not None:
            label = "forme 3D"
        elif photo:
            _, folder = photo3d.load(self.settings, _photo_name(self.journey))
            path, label = folder / photo3d.MODEL, "photo"
        else:
            path, label = self._files()[0], "fichier 3D"
        tell("recherche du meilleur assemblage")
        up = natural_up(path) if path else "z"
        if self.journey.lying:
            up = "z" if up == "y" else "y"
        options = Options(size=self.journey.size, up=up, turn="auto" if photo else 0.0, seal=photo)
        version, _ = generate_version(
            self.store,
            self.journey.project or self.journey.title,
            options,
            file=path,
            shape=drawn,
            label=label,
            library=self.library,
        )
        self.journey.project, self.journey.version = version.project_id, version.number
        detail = _pieces(version.bricks)
        if check_version(self.store, version, self.library).status == "error":
            detail += ", dont certaines ne tiennent pas : à regarder avant de continuer"
        return "waiting", detail

    def _set_model(self, tell: Tell) -> Outcome:
        from brick_factory.sources.set_import import load_check, set_version

        if self.library is None:
            raise BrickFactoryError(
                "la bibliothèque de pièces LDraw n'est pas installée : voir la page Dépannage"
            )
        tell("recherche du modèle 3D")
        file = next(iter(self._files()), None)
        version = set_version(self.journey.title, self.store, self.library, file)
        self.journey.project, self.journey.version = version.project_id, version.number
        self.journey.title = self.store.project(version.project_id).name
        detail = _pieces(version.bricks)
        check = load_check(self.store, version)
        if check is not None and check.layout == "parts":
            detail += ", posées à plat : personne n'a publié de modèle 3D de ce set"
        elif check is not None and check.missing:
            detail += f", {sum(d.count for d in check.missing)} de la boîte manquent"
        elif check is not None:
            detail += ", toutes celles de la boîte"
        return "done", detail

    def notice(self, tell: Tell) -> Outcome:
        from brick_factory.instructions import build as notices

        version = self._version()
        try:
            notices.check_ready(self.store, version, self.library)
        except NoModelError as error:
            return self._original_notice(error.set_number, tell)
        if notices.status(self.store, version)["status"] not in ("ready", "running"):
            notices.start(self.store, version, self.library)
        while (state := notices.status(self.store, version, 1.0))["status"] == "running":
            tell("dessin des pages", state.get("pages_done", 0), state.get("pages_total", 0))
        if state["status"] != "ready":
            raise BrickFactoryError(state.get("error", "la notice n'a pas été écrite"))
        return "done", f"{state['steps']} étapes sur {state['pages']} pages"

    def _original_notice(self, number: str, tell: Tell) -> Outcome:
        """Sans modèle 3D, la notice de LEGO ou un scan d'Internet Archive."""
        from brick_factory.sources import manuals

        tell("recherche de la notice d'origine")
        try:
            manual = manuals.find(self.settings, number)
        except NotFoundError:
            return "skipped", "introuvable chez LEGO et Internet Archive : Claude peut la chercher"
        if not manuals.is_complete(self.settings, manual):
            manuals.start(self.settings, number)
            while not manuals.wait(self.settings, number, 1.0):
                tell(f"téléchargement depuis {manual.source}")
        if not manuals.is_complete(self.settings, manual):
            raise BrickFactoryError(manuals.last_words(self.settings, number))
        return "done", f"notice d'origine ({manual.source})"

    def plates(self, tell: Tell) -> Outcome:
        from brick_factory.fabrication import build as fabrication

        version = self._version()
        running = fabrication.status(self.store, version)["status"] == "running"
        journey, options = self.journey, fabrication.default_options(self.store, version)
        chosen = False
        if journey.goal == "shape":
            options = shapes.print_options(journey.size_mm, journey.color, journey.layer_height)
            chosen = True  # la taille ou la couleur ont pu changer : refaire le plateau
        if running or chosen or fabrication.load(self.store, version) is None:
            if not running:
                fabrication.start(self.store, version, options=options)
            self._follow("rangement des pièces", tell)
        plan = fabrication.require(self.store, version)
        if not plan.plates and plan.from_stock:
            return "done", f"rien à imprimer : les {plan.from_stock} pièces sont dans ton stock"
        colors = len({p.color_code for p in plan.plates})
        detail = f"{_many(len(plan.plates), 'plateau', 'plateaux')}, {_many(colors, 'couleur')}"
        if plan.from_stock:
            detail += f", {_many(plan.from_stock, 'pièce')} de ton stock"
        if lost := sum(s.count for s in plan.skipped):
            detail += f", {_many(lost, 'pièce')} à acheter ou à faire autrement"
        return "done", detail

    def slice(self, tell: Tell) -> Outcome:
        from brick_factory.fabrication import build as fabrication

        plan = fabrication.load(self.store, self._version())
        if plan is not None and not plan.plates:
            return "done", "rien à découper"
        if find_tool("bambu_studio", self.settings) is None and (
            find_tool("orcaslicer", self.settings) is None
        ):
            raise BrickFactoryError(
                "Bambu Studio n'est pas installé. Les plateaux sont prêts, mais pas découpés : "
                "voir la page Dépannage"
            )
        version = self._version()
        if fabrication.status(self.store, version)["status"] != "running" and any(
            p.sliced is None for p in fabrication.require(self.store, version).plates
        ):
            fabrication.start(self.store, version)
        self._follow("découpe", tell)
        plan = fabrication.require(self.store, version)
        failed = [p for p in plan.plates if p.sliced is None]
        if failed:
            numbers = ", ".join(str(p.number) for p in failed)
            raise BrickFactoryError(f"plateau {numbers} non découpé : {failed[0].error}")
        seconds = sum(p.sliced.seconds for p in plan.plates if p.sliced)
        grams = sum(p.sliced.grams for p in plan.plates if p.sliced)
        return "done", f"{fabrication.duration(seconds)} d'impression, {grams:.0f} g d'ABS"

    def _follow(self, what: str, tell: Tell) -> None:
        from brick_factory.fabrication import build as fabrication

        version = self._version()
        while (state := fabrication.status(self.store, version, 1.0))["status"] == "running":
            tell(what, state.get("done", 0), state.get("total", 0))
        if state["status"] == "failed":
            raise BrickFactoryError(state["error"])


def _drawn(settings: Settings, journey: Journey) -> Version | None:
    """Dernière version de la forme lisse de ce parcours, si elle existe."""
    if journey.shape is None:
        return None
    try:
        return shapes.find(Store(settings), journey.shape)
    except NotFoundError:
        return None


def _size(drawn: Version, store: Store) -> str:
    sides = " × ".join(f"{v / 10:.1f}" for v in shapes.recipe(store, drawn).size_mm)
    return f"{sides} cm".replace(".", ",")


def _built(settings: Settings, journey: Journey) -> Version | None:
    """Dernière version du projet, ou ``None`` s'il est encore vide."""
    try:
        return Store(settings).version(journey.project or "")
    except NotFoundError:
        return None


def _photo_name(journey: Journey) -> str:
    return slugify(journey.title)


def _many(count: int, word: str, many: str = "") -> str:
    return f"{count} {(many or word + 's') if count > 1 else word}"


def _pieces(count: int) -> str:
    return _many(count, "pièce")


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:]
