"""Étiquettes, vitrine, exports et statistiques."""

import csv
import io
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from fastapi.testclient import TestClient

from brick_factory import doctor
from brick_factory.api.app import create_app
from brick_factory.config import Settings
from brick_factory.errors import BrickFactoryError
from brick_factory.guide import library as shelves
from brick_factory.guide import showcase, statistics
from brick_factory.guide.tags import all_tags, change_tags, set_tags
from brick_factory.project.model import Brick, place
from brick_factory.project.prints import PrintDesk
from brick_factory.project.store import Store
from brick_factory.sources import exchange
from brick_factory.sources.rebrickable_catalog import Catalog

VIEWER = {"X-Brick-Factory": "viewer"}


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ni bibliothèque LDraw ni catalogue, même s'ils sont installés ici."""

    def missing(_: Catalog) -> None:
        raise BrickFactoryError("pas de catalogue")

    monkeypatch.setattr(doctor, "ldraw_root", lambda *_: None)
    monkeypatch.setattr(Catalog, "snapshot", missing)
    monkeypatch.setattr(Catalog, "color_ids", missing_colors)


def missing_colors(*_: object) -> None:
    raise BrickFactoryError("pas de catalogue")


@pytest.fixture
def store(settings: Settings) -> Store:
    store = Store(settings)
    for name in ("Tour", "Phare"):
        project = store.create_project(name)
        model = place(
            name,
            [
                Brick(part="3001", color="rouge"),
                Brick(part="3001", color="rouge", x=4),
                Brick(part="4073", color="gris foncé", z=3, step=2),
            ],
        )
        store.add_version(project.id, model, model.to_ldraw())
    return store


@pytest.fixture
def client(store: Store) -> TestClient:
    return TestClient(create_app(store.settings), base_url="http://127.0.0.1:8765")


# --- Étiquettes ---------------------------------------------------------------------------


def test_tags_are_cleaned_and_shared(store: Store) -> None:
    assert set_tags(store, "tour", ["#Vaisseau", " été  2026 ", "vaisseau", ""]) == [
        "été 2026",
        "Vaisseau",
    ]
    assert set_tags(store, "phare", ["VAISSEAU"]) == ["Vaisseau"]
    assert change_tags(store, "phare", add=["cadeau"], remove=["vaisseau"]) == ["cadeau"]
    with pytest.raises(BrickFactoryError, match="trop longue"):
        set_tags(store, "phare", ["x" * 35])
    with pytest.raises(BrickFactoryError, match="trop d'étiquettes"):
        set_tags(store, "phare", [str(n) for n in range(14)])
    assert all_tags(store)["phare"] == ["cadeau"]  # un refus ne change rien


def test_tags_reach_the_library_and_need_the_viewer(client: TestClient) -> None:
    assert client.put("/api/projects/tour/tags", json={"tags": ["a"]}).status_code == 403
    saved = client.put("/api/projects/tour/tags", json={"tags": ["cadeau"]}, headers=VIEWER)
    assert saved.json() == {"tags": ["cadeau"]}
    shelf = {p["id"]: p["tags"] for p in client.get("/api/library").json()}
    assert shelf == {"tour": ["cadeau"], "phare": []}


# --- Exports ------------------------------------------------------------------------------


def test_studio_gets_the_whole_model(client: TestClient, store: Store) -> None:
    answer = client.get("/api/projects/tour/versions/1/export/studio")
    assert answer.text == store.load_ldraw(store.version("tour"))
    assert "attachment" in answer.headers["content-disposition"]
    assert "tour-v001-studio.ldr" in answer.headers["content-disposition"]
    assert client.get("/api/projects/tour/versions/1/export/autre").status_code == 422


def test_rebrickable_list_uses_its_numbers(store: Store) -> None:
    made = exchange.export(store, store.version("tour"), "rebrickable")
    rows = list(csv.DictReader(io.StringIO(made.content)))
    assert rows == [
        {"Part": "3001", "Color": "4", "Quantity": "2"},
        {"Part": "6141", "Color": "72", "Quantity": "1"},
    ]
    assert made.pieces == 3
    assert "non vérifiés" in made.notes[0]


def test_bricklink_list_uses_its_colors(store: Store) -> None:
    made = exchange.export(store, store.version("tour"), "bricklink")
    items = [{e.tag: e.text for e in item} for item in ET.fromstring(made.content)]
    assert items == [
        {"ITEMTYPE": "P", "ITEMID": "3001", "COLOR": "5", "MINQTY": "2"},
        {"ITEMTYPE": "P", "ITEMID": "4073", "COLOR": "85", "MINQTY": "1"},
    ]


def test_unknown_color_and_own_part_are_reported(store: Store) -> None:
    model = store.load_model(store.version("tour"))
    model.bricks[0].color_code = 10_002
    model.bricks[2].ldraw_id, model.embedded = "maison", {"maison.dat": "0 Pièce"}
    version = store.add_version("tour", model, "0 essai")
    bricklink = exchange.export(store, version, "bricklink")
    assert bricklink.pieces == 2
    assert "couleur 10002" in bricklink.notes[0] and "1 pièce propre" in bricklink.notes[1]
    assert "<COLOR>" in bricklink.content and "10002" not in bricklink.content
    assert ",9999," in exchange.export(store, version, "rebrickable").content
    assert "jointe" in exchange.export(store, version, "studio").notes[0]


def test_export_is_saved_beside_the_versions(store: Store) -> None:
    version = store.version("tour")
    path, _ = exchange.save(store, version, "bricklink")
    assert path == store.settings.projects_dir / "tour" / "exports" / "tour-v001-bricklink.xml"
    assert store.current_digest(version) == version.digest  # la version n'a pas changé


# --- Vitrine ------------------------------------------------------------------------------


def test_showcase_tells_the_model(client: TestClient, store: Store) -> None:
    text = client.put(
        "/api/projects/tour/story", json={"text": " Une  tour. "}, headers=VIEWER
    ).json()
    assert text == {"story": "Une tour."}
    card = client.get("/api/projects/tour/showcase").json()
    assert (card["name"], card["story"], card["shape"]) == ("Tour", "Une tour.", False)
    assert {f["label"]: f["value"] for f in card["facts"]} == {"Pièces": "3", "Sortes": "2"}
    assert [(c["name"], c["count"]) for c in card["colors"]] == [("rouge", 2), ("gris foncé", 1)]
    with pytest.raises(BrickFactoryError, match="trop long"):
        showcase.set_story(store, "tour", "x" * 611)
    assert showcase.set_story(store, "tour", "") == showcase.story(store, "tour") == ""


def test_poster_is_redrawn_only_when_it_changes(
    store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    image = pytest.importorskip("PIL.Image")
    drawn = tmp_path / "modele.png"
    image.new("RGBA", (40, 30), (200, 0, 0, 255)).save(drawn)
    monkeypatch.setattr(showcase, "picture", lambda *_: drawn)
    first = showcase.poster(store, "tour", None)
    assert image.open(first).size == (showcase.WIDTH, showcase.HEIGHT)
    assert showcase.poster(store, "tour", None) == first
    showcase.set_story(store, "tour", "Mot" * 60 + " et une suite assez longue. " * 15)
    second = showcase.poster(store, "tour", None)
    assert second != first and not first.exists()


# --- Statistiques -------------------------------------------------------------------------


def _printed(store: Store, project: str, printer: str, result: str, parts: str, day: str) -> None:
    PrintDesk(store)
    with store._db() as db:
        db.execute(
            "INSERT INTO prints (approval_id, project_id, version, plate, printer, job, color, "
            "parts, grams, started_at, ended_at, result) VALUES ('', ?, 1, 1, ?, 'j', 4, ?, 10, "
            "?, ?, ?)",
            (project, printer, parts, f"{day}T10:00:00+00:00", f"{day}T12:00:00+00:00", result),
        )


def test_statistics_keep_simulated_prints_apart(client: TestClient, store: Store) -> None:
    empty = client.get("/api/statistics").json()
    assert empty["real"]["pieces"] == 0 and empty["real"]["months"] == []
    _printed(store, "tour", "x2d", "done", '{"3001": 8}', "2026-10-05")
    _printed(store, "phare", "x2d", "failed", '{"3001": 5}', "2026-12-05")
    _printed(store, "tour", "simulated", "done", '{"3003": 99}', "2026-12-05")
    shelves.set_built(store, "tour", True)
    result = statistics.statistics(store)
    real = result["real"]
    assert (real["pieces"], real["plates"], real["failed"]) == (8, 1, 1)
    assert (real["grams"], real["seconds"]) == (20, 4 * 3600)
    assert [m["month"] for m in real["months"]][:3] == ["2026-10", "2026-11", "2026-12"]
    assert [m["pieces"] for m in real["months"]][:3] == [8, 0, 0]
    assert result["simulated"]["pieces"] == 99
    assert result["library"] == {"projects": 2, "bricks": 6, "shapes": 0, "built": 1}


def test_statistics_prefer_the_sliced_duration(store: Store) -> None:
    _printed(store, "tour", "x2d", "done", '{"3001": 8}', "2026-12-05")
    _printed(store, "tour", "x2d", "failed", '{"3001": 8}', "2026-12-05")
    with store._db() as db:
        db.execute("INSERT INTO print_facts VALUES (1, 3600, '{}', '', 0)")
        db.execute("INSERT INTO print_facts VALUES (2, 14400, '{}', '', 0)")
    real = statistics.statistics(store)["real"]
    # Finie en 1 h, vue finie 2 h après ; l'autre, arrêtée à la moitié de ses 4 h.
    assert (real["seconds"], real["grams"]) == (3600 + 7200, 15)


def test_statistics_keep_the_name_of_deleted_projects(store: Store) -> None:
    _printed(store, "tour", "x2d", "done", '{"3001": 8}', "2026-12-05")
    store.trash("tour")
    [row] = statistics.statistics(store)["real"]["projects"]
    assert (row["id"], row["name"], row["pieces"]) == (None, "Tour", 8)


def test_months_are_continuous_and_limited() -> None:
    months = statistics._months(["2020-01"])
    assert len(months) == statistics.MONTHS and months == sorted(months)
