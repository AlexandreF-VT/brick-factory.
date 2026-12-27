"""Création : variantes, couleurs, stock, mécanismes, mosaïque, minifigs."""

import asyncio
import io
import json
import os
import time
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from brick_factory import remix
from brick_factory.api.app import create_app
from brick_factory.checks.report import check_model, check_version
from brick_factory.config import Settings
from brick_factory.engine import minifig, mosaic, motion, reuse, variants
from brick_factory.engine.generate import Options, generate, save, source_meshes
from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.fabrication import build as fabrication
from brick_factory.fabrication.presets import process_name
from brick_factory.fabrication.profiles import load_printer
from brick_factory.guide.library import set_built
from brick_factory.instructions.build import MOSAIC_PIECES
from brick_factory.mcp_server.server import mcp
from brick_factory.project import palettes
from brick_factory.project.model import Brick, place
from brick_factory.project.prints import set_stock
from brick_factory.project.store import Store, Version
from brick_factory.sources.ldraw_geometry import LDrawLibrary, open_library

pytest.importorskip("scipy")
pytest.importorskip("trimesh")
Pictures = pytest.importorskip("PIL.Image")

VIEWER = {"X-Brick-Factory": "viewer"}


@pytest.fixture
def store(settings: Settings) -> Store:
    return Store(settings)


@pytest.fixture(scope="session")
def library() -> LDrawLibrary:
    """Bibliothèque LDraw complète du poste ; elle n'est pas dans le dépôt ni sur la CI."""
    usual = Path.home() / ".cache" / "pyldraw3" / "complete" / "ldraw"
    root = Path(os.environ.get("BRICK_FACTORY_LDRAW_LIBRARY") or usual)
    if not (root / "parts" / "3001.dat").is_file():
        pytest.skip("bibliothèque LDraw absente")
    return open_library(root)


def _generated(store: Store, name: str, size: int = 12, **more: Any) -> Version:
    source = {"example": name}
    meshes, options = source_meshes(store, source, Options(size=size, tries=2, **more))
    store.create_project(name)
    return save(store, name, generate(meshes, options), options, source, "", None)


def _count(store: Store, version: Version) -> Counter[tuple[str, int]]:
    return Counter((b.ldraw_id, b.color_code) for b in store.load_model(version).bricks)


# --- Variantes -------------------------------------------------------------------------


def test_three_variants_can_be_compared_and_one_kept(store: Store) -> None:
    start = _generated(store, "maison", 14)
    assert variants.listing(store, "maison") == []
    made = variants.propose(store, "maison")
    assert [v.number for v in made] == [2, 3, 4]
    rows = {r["kind"]: r for r in variants.listing(store, "maison")}
    assert list(rows) == ["départ", "compacte", "détaillée", "économe"]
    assert rows["compacte"]["bricks"] < rows["départ"]["bricks"] < rows["détaillée"]["bricks"]
    assert rows["économe"]["bricks"] < rows["départ"]["bricks"]
    assert rows["économe"]["size_mm"][:2] == rows["départ"]["size_mm"][:2]
    for version in made:
        assert check_version(store, version, None).status != "error"
    kept = variants.keep(store, "maison", 2)
    assert (kept.number, _count(store, kept)) == (5, _count(store, made[0]))
    assert variants.keep(store, "maison", 5).number == 5  # déjà la dernière
    # La variante d'une variante part toujours du modèle de départ.
    assert variants.origin(store, made[0]).version == start.number


def test_a_model_without_shape_cannot_be_redone(store: Store) -> None:
    store.create_project("Tour")
    model = place("Tour", [Brick(part="3001")])
    store.add_version("tour", model, model.to_ldraw())
    with pytest.raises(BrickFactoryError, match="forme 3D"):
        variants.propose(store, "tour")


# --- Couleurs --------------------------------------------------------------------------


def test_a_palette_keeps_pieces_and_the_order_of_light(store: Store) -> None:
    start = _generated(store, "voiture", 16)
    before = store.load_model(start)
    made, _ = palettes.recolor_version(store, start, palette="Océan")
    after = store.load_model(made)
    where = [(b.ldraw_id, b.x, b.y, b.z, b.step) for b in before.bricks]
    assert where == [(b.ldraw_id, b.x, b.y, b.z, b.step) for b in after.bricks]
    pairs = {
        palettes.lightness(a.color_value): palettes.lightness(b.color_value)
        for a, b in zip(before.bricks, after.bricks, strict=True)
    }
    levels = [pairs[light] for light in sorted(pairs)]
    assert levels == sorted(levels)


def test_new_colors_survive_when_the_model_is_redone(store: Store) -> None:
    start = _generated(store, "voiture", 16)
    first, _ = palettes.recolor_version(store, start, palette="Océan")
    second, _ = palettes.recolor_version(store, first, palette="Automne")
    [small] = variants.propose(store, "voiture", second.number, ["économe"])
    wanted = {b.color_name for b in store.load_model(second).bricks}
    assert {b.color_name for b in store.load_model(small).bricks} <= wanted


def test_recolor_refuses_what_makes_no_sense(store: Store) -> None:
    start = _generated(store, "arbre", 8)
    with pytest.raises(NotFoundError, match="palette inconnue"):
        palettes.recolor_version(store, start, palette="Fluo")
    with pytest.raises(BrickFactoryError):
        palettes.recolor_version(store, start)
    with pytest.raises(BrickFactoryError):
        palettes.recolor_version(store, start, changes={"violet": "blanc"})


# --- Avec mes pièces -------------------------------------------------------------------


def test_rebuild_never_uses_more_than_the_stock(store: Store) -> None:
    big = _generated(store, "maison", 16)
    owned = _count(store, big)
    for (part, color), number in owned.items():
        set_stock(store, "part", part, color, number)
    _generated(store, "voiture", 14)
    version, made = reuse.rebuild(store, "voiture")
    used = _count(store, version)
    assert used
    assert not used - owned
    assert made.options.size <= 14
    assert reuse.missing(store, version)["missing"] == 0
    assert check_version(store, version, None).status != "error"
    # Ses plateaux prennent d'office dans le stock.
    assert fabrication.default_options(store, version).use_stock


def test_pieces_of_a_built_model_are_set_aside(store: Store) -> None:
    version = _generated(store, "maison", 12)
    for (part, color), number in _count(store, version).items():
        set_stock(store, "part", part, color, number)
    assert sum(reuse.inventory(store).free.values()) == version.bricks
    set_built(store, "maison", True)
    kept = reuse.inventory(store)
    assert sum(kept.free.values()) == 0
    assert sum(kept.set_aside.values()) == version.bricks
    assert sum(reuse.inventory(store, take_apart=True).free.values()) == version.bricks


def test_an_empty_stock_is_explained(store: Store) -> None:
    _generated(store, "arbre", 8)
    with pytest.raises(NotFoundError, match="stock"):
        reuse.rebuild(store, "arbre")


# --- Mécanismes ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "wanted"),
    [
        ("voiture", {"kind": "roues"}),
        ("maison", {"kind": "couvercle"}),
        ("boule", {"kind": "tourelle"}),
        ("maison", {"kind": "hélice", "motor": True}),
    ],
)
def test_mechanisms_hold_and_turn(
    store: Store, library: LDrawLibrary, name: str, wanted: dict[str, Any]
) -> None:
    _generated(store, name, 16)
    version, _, _ = motion.animate_version(
        store, name, motion.Mechanism(**wanted), size=18, library=library
    )
    moving = motion.load(store, version)
    assert moving is not None
    [joint, *_] = moving.joints
    assert joint.kind == wanted["kind"]
    pieces = [n for part in joint.parts for n in part.pieces]
    assert pieces
    assert len(set(pieces)) == len(pieces)
    assert max(pieces) < version.bricks
    assert bool(moving.to_buy) == bool(wanted.get("motor"))
    assert check_version(store, version, library).status != "error"


def test_only_a_spinner_takes_a_motor(store: Store, library: LDrawLibrary) -> None:
    _generated(store, "maison", 16)
    with pytest.raises(BrickFactoryError, match="hélice"):
        motion.animate_version(
            store, "maison", motion.Mechanism(kind="roues", motor=True), library=library
        )


def test_mechanisms_need_the_library(store: Store) -> None:
    _generated(store, "voiture", 12)
    with pytest.raises(BrickFactoryError, match="setup ldraw"):
        motion.animate_version(store, "voiture", motion.Mechanism(kind="roues"))


# --- Mosaïque --------------------------------------------------------------------------


def _photo(width: int = 80, height: int = 60) -> bytes:
    """Rouge à gauche, bleu à droite, bande blanche en haut."""
    pixels = np.zeros((height, width, 3), dtype=np.uint8)
    pixels[:, : width // 2] = (180, 0, 0)
    pixels[:, width // 2 :] = (30, 90, 168)
    pixels[: height // 5] = 255
    out = io.BytesIO()
    Pictures.fromarray(pixels).save(out, "PNG")
    return out.getvalue()


def test_a_mosaic_shows_the_photo_the_right_way_up(store: Store) -> None:
    options = mosaic.Mosaic(width=32, height=32, tones="couleurs", contrast=1)
    version, grid = mosaic.create(store, "Drapeau", _photo(), options)
    model = store.load_model(version)
    top = {(b.x, b.y): b.color_name for b in model.bricks if "ronde 1×1" in b.name}
    assert len(top) == 32 * 32
    assert (top[0, 0], top[31, 0], top[0, 31]) == ("rouge", "bleu", "blanc")
    assert len(grid.colors) <= options.max_colors
    assert mosaic.is_mosaic(store, version)
    assert check_model(model).status != "error"
    # Une couleur d'une section fait une étape : pas une étape toutes les six pièces.
    steps = Counter(b.step for b in model.bricks)
    assert max(steps.values()) > MOSAIC_PIECES


def test_mosaic_limits(store: Store) -> None:
    photo = mosaic.open_photo(_photo())
    few = mosaic.pixels(photo, mosaic.Mosaic(tones="couleurs", max_colors=2, dither=True))
    assert len(few.colors) == 2
    assert mosaic.picture(few).startswith(b"\x89PNG")
    with pytest.raises(BrickFactoryError, match="photo illisible"):
        mosaic.open_photo(b"pas une photo")
    with pytest.raises(NotFoundError):
        mosaic.open_photo(Path("absente.jpg"))


# --- Minifigs --------------------------------------------------------------------------


def test_minifig_pieces_and_relief(store: Store, library: LDrawLibrary) -> None:
    wanted = minifig.Minifig(text="af", face="sourire", tool=minifig.choices()["tool"][1])
    version = minifig.create(store, "Mini", wanted, library)
    model = store.load_model(version)
    assert sorted(model.embedded) == ["bf-tete.dat", "bf-torse.dat"]
    assert minifig.load(store, version) == wanted
    assert wanted.text == "AF"
    assert check_version(store, version, library).status != "error"
    options = fabrication.default_options(store, version)
    assert (options.nozzle, options.layer_height) == (0.2, 0.08)


def test_unknown_minifig_choices_are_listed() -> None:
    with pytest.raises(NotFoundError, match="cheveux courts"):
        minifig.build(minifig.Minifig(hair="crête"))
    with pytest.raises(ValueError, match="caractère"):
        minifig.Minifig(text="é!")


def test_fine_nozzle_presets() -> None:
    printer = load_printer("bambu_x2d")
    assert "0.2 nozzle" in process_name(printer, 0.08, 0.2)
    assert "0.2 nozzle" not in process_name(printer, 0.12)
    with pytest.raises(BrickFactoryError, match=r"0\.2 mm"):
        process_name(printer, 0.2, 0.2)


# --- Dans l'app ------------------------------------------------------------------------


@pytest.fixture
def client(settings: Settings) -> TestClient:
    return TestClient(create_app(settings), base_url="http://127.0.0.1:8765")


def test_app_recolors_and_keeps(client: TestClient, store: Store) -> None:
    _generated(store, "arbre", 8)
    url = "/api/projects/arbre/versions/1"
    found = client.get(f"{url}/remix").json()
    assert (found["refused"], found["size"], found["job"]) == ("", 8, {"status": "idle"})
    assert found["stock"]["free_pieces"] == 0
    changes = {old: new["code"] for old, new in found["palettes"][0]["changes"].items()}
    assert client.post(f"{url}/recolor", json={"changes": changes}).status_code == 403
    made = client.post(f"{url}/recolor", json={"changes": changes}, headers=VIEWER).json()
    assert made["version"] == 2
    kept = client.post(f"{url}/keep", headers=VIEWER).json()
    assert kept["version"] == 3
    data = client.get("/api/projects/arbre/versions/3").json()
    assert (data["motion"], data["flat"]) == (None, False)


def test_app_follows_a_long_job(client: TestClient, store: Store) -> None:
    _generated(store, "arbre", 8)
    url = "/api/projects/arbre/remix"
    wish = {"action": "variants", "version": 1}
    assert client.post(url, json=wish).status_code == 403
    assert client.post(url, json={"action": "motion", "version": 1}, headers=VIEWER).is_error
    job = client.post(url, json=wish, headers=VIEWER).json()
    assert job["action"] == "variants"
    for _ in range(300):
        if (job := client.get(url).json())["status"] != "running":
            break
        time.sleep(0.2)
    assert (job["status"], job.get("error")) == ("done", None)
    assert len(client.get("/api/projects/arbre/variants").json()) == 4
    client.delete(url, headers=VIEWER)
    assert client.get(url).json() == {"status": "idle"}


def test_a_failed_job_says_why(store: Store) -> None:
    _generated(store, "arbre", 8)
    remix.start(store, "arbre", remix.Wish(action="stock", version=1))
    for _ in range(300):
        if (state := remix.state(store, "arbre"))["status"] != "running":
            break
        time.sleep(0.2)
    assert state["status"] == "failed"
    assert "stock" in state["error"]


def test_app_mosaic(client: TestClient, store: Store) -> None:
    form = {"options": json.dumps({"width": 16, "height": 16, "tones": "couleurs"})}
    photo = {"photo": ("photo.png", _photo())}
    seen = client.post("/api/mosaics/preview", data=form, files=photo, headers=VIEWER).json()
    assert seen["picture"].startswith("data:image/png;base64,")
    assert store.projects() == []
    form["title"] = "Drapeau"
    made = client.post("/api/mosaics", data=form, files=photo, headers=VIEWER).json()
    assert made == {"project": "drapeau", "version": 1}
    assert client.get("/api/projects/drapeau/versions/1").json()["flat"] is True
    # Un nom déjà pris n'ajoute pas une version à un projet sans rapport.
    again = client.post("/api/mosaics", data=form, files=photo, headers=VIEWER)
    assert (again.status_code, store.project("drapeau").latest) == (400, 1)


def test_tools_for_claude(store: Store, tmp_path: Path) -> None:
    def use(tool: str, **arguments: Any) -> Any:
        result = asyncio.run(mcp.call_tool(tool, arguments))
        assert not getattr(result, "is_error", False), result
        return json.loads(result.content[0].text)  # type: ignore[union-attr]

    _generated(store, "arbre", 8)
    made = use("model_recolor", project="arbre", palette="Océan")
    assert made["version"] == 2
    made = use("model_variants", project="arbre")
    assert made["status"] == "done"
    assert [r["kind"] for r in made["variants"]][1:] == ["compacte", "détaillée", "économe"]
    (tmp_path / "photo.png").write_bytes(_photo())
    options = {"width": 16, "height": 16}
    made = use("mosaic_create", project="Mur", photo=str(tmp_path / "photo.png"), options=options)
    assert (made["project"], made["pieces"]) == ("mur", 257)


def test_app_minifig_choices(client: TestClient) -> None:
    found = client.get("/api/minifigs/choices").json()
    assert found["defaults"]["hair"] in found["hair"]
    assert {"jaune", "rouge"} <= {c["name"] for c in found["colors"]}
