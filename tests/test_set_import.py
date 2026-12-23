import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

pytest.importorskip("rebrickable")

from pydantic import SecretStr

from brick_factory.api.app import create_app
from brick_factory.config import Settings
from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.mcp_server.server import mcp
from brick_factory.project.store import Store
from brick_factory.sources import manuals, omr
from brick_factory.sources.ldraw_geometry import LDrawLibrary
from brick_factory.sources.set_import import import_set

from .catalog_fixture import Catalog, build_catalog

I = "1 0 0 0 1 0 0 0 1"  # noqa: E741
SOURCE = f"""0 FILE 9001 - Camion.ldr
0 Camion
0 Author: Une Personne [pseudo]
1 4 40 -24 20 {I} 3001.dat
1 4 40 -48 20 {I} 3001.dat
0 STEP
1 7 10 -56 10 {I} 3024.dat
1 7 10 -64 10 0.8 0.6 0 -0.6 0.8 0 0 0 1 3024.dat
"""


@pytest.fixture
def library(tmp_path: Path) -> LDrawLibrary:
    root = tmp_path / "ldraw"
    (root / "parts").mkdir(parents=True)
    (root / "p").mkdir()
    for name, x, y, z in (("3001", 40, 24, 20), ("3024", 10, 8, 10)):
        faces = "".join(
            f"4 16 -{x} {h} -{z} {x} {h} -{z} {x} {h} {z} -{x} {h} {z}\n" for h in (0, y)
        )
        (root / f"parts/{name}.dat").write_text(f"0 Pièce {name}\n0 !LDRAW_ORG Part\n{faces}")
    (root / "LDConfig.ldr").write_text("0 !COLOUR Light_Grey CODE 7 VALUE #9BA19D EDGE #333333\n")
    return LDrawLibrary(root)


@pytest.fixture
def source(tmp_path: Path) -> Path:
    path = tmp_path / "camion.mpd"
    path.write_text(SOURCE, encoding="utf-8")
    return path


@pytest.fixture
def ready(
    settings: Settings, library: LDrawLibrary, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Settings:
    catalog = build_catalog(tmp_path / "catalogue")
    for module in ("set_import", "rebrickable_catalog"):
        monkeypatch.setattr(f"brick_factory.sources.{module}.Catalog", lambda: catalog)
    monkeypatch.setattr("brick_factory.doctor.ldraw_root", lambda *_: library.root)
    return settings


def test_import_from_a_file(ready: Settings, library: LDrawLibrary, source: Path) -> None:
    store = Store(ready)
    result = import_set("9001", store, library, file=source)
    assert (result.version.project_id, result.version.number) == ("9001-1-camion-d-essai", 1)
    assert "Une Personne [pseudo]" in result.version.note
    assert result.check is not None
    assert (result.check.official, result.check.matched, result.check.model) == (6, 4, 4)
    assert [(d.part, d.count) for d in result.check.missing] == [("3024", 1), ("973pr01c01", 1)]

    folder = store.version_dir(result.version.project_id, 1)
    assert (folder / "source.mpd").read_text(encoding="utf-8") == SOURCE
    assert json.loads((folder / "inventory.json").read_text())["set_number"] == "9001-1"

    # Réimporter le même fichier ne crée pas de version.
    assert import_set("9001-1", store, library, file=source).version.number == 1
    source.write_text(SOURCE + f"1 0 0 0 0 {I} 3024.dat\n", encoding="utf-8")
    assert import_set("9001-1", store, library, file=source).version.number == 2


def test_import_without_catalog_still_works(
    ready: Settings, library: LDrawLibrary, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def absent() -> None:
        raise BrickFactoryError("catalogue absent : lancer bf setup catalog")

    monkeypatch.setattr("brick_factory.sources.set_import.Catalog", absent)
    result = import_set("9001", Store(ready), library, file=source)
    assert result.check is None
    assert result.version.project_id == "9001-1-camion"
    assert any("bf setup catalog" in w for w in result.warnings)


def test_import_from_the_omr(
    ready: Settings, library: LDrawLibrary, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = []

    def fetch(number: str, model_name: str | None, cache: Path) -> omr.Found:
        asked.append((number, model_name, cache))
        return omr.Found(f"{number}.mpd", SOURCE.encode())

    monkeypatch.setattr(omr, "fetch", fetch)
    store = Store(ready)
    assert "LDraw OMR, 9001-1.mpd" in import_set("9001", store, library).version.note
    # Un modèle secondaire a son propre projet et n'est pas comparé à l'inventaire du set.
    other = import_set("9001", store, library, model_name="Remorque")
    assert other.version.project_id == "9001-1-camion-d-essai-remorque"
    assert other.check is None
    cache = ready.cache_dir / "omr"
    assert asked == [("9001-1", None, cache), ("9001-1", "Remorque", cache)]


def test_set_without_model_gives_its_parts(
    ready: Settings, library: LDrawLibrary, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def absent(number: str, model_name: str | None, cache: Path) -> omr.Found:
        raise NotFoundError("pas dans l'OMR")

    monkeypatch.setattr(omr, "fetch", absent)
    done = _use("set_import", set_number="9001")
    assert (done["bricks_count"], done["inventory"]["layout"]) == (5, "parts")
    assert done["inventory"]["matched"] == 5
    assert done["inventory"]["missing"] == ["1× 973pr01c01 Torso with Arms, Red"]
    assert done["instructions"].endswith("/9001")
    assert "non assemblée" in done["source"]
    # Un vrai modèle trouvé plus tard devient la version suivante du même projet.
    model = import_set("9001", Store(ready), library, file=source)
    assert (model.version.project_id, model.version.number) == (done["project"], 2)
    assert model.check is not None and model.check.layout == "model"
    # Un modèle secondaire introuvable reste une erreur.
    with pytest.raises(NotFoundError):
        import_set("9001", Store(ready), library, model_name="Remorque")


def test_import_survives_an_api_failure(
    ready: Settings, library: LDrawLibrary, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_: Any) -> None:
        raise BrickFactoryError("API Rebrickable : clé refusée")

    monkeypatch.setattr(Catalog, "ldraw_ids", refuse)
    store = Store(ready.model_copy(update={"rebrickable_api_key": SecretStr("cle")}))
    source.write_text(SOURCE + f"1 0 0 0 0 {I} 3001.dat\n", encoding="utf-8")
    result = import_set("9001", store, library, file=source)
    assert result.check is not None
    assert any("clé refusée" in w for w in result.warnings)


def test_unreadable_files(ready: Settings, library: LDrawLibrary, tmp_path: Path) -> None:
    store = Store(ready)
    with pytest.raises(NotFoundError, match=r"absent\.mpd"):
        import_set("9001", store, library, file=tmp_path / "absent.mpd")
    studio = tmp_path / "set.io"
    studio.write_bytes(b"PK\x03\x04")
    with pytest.raises(BrickFactoryError, match="Studio"):
        import_set("9001", store, library, file=studio)
    assert store.projects() == []  # rien de créé quand l'import échoue


def _use(tool: str, **arguments: Any) -> dict[str, Any]:
    result = asyncio.run(mcp.call_tool(tool, arguments))
    return json.loads(result.content[0].text)  # type: ignore[union-attr, no-any-return]


def test_tools(ready: Settings, source: Path) -> None:
    found = _use("set_search", query="camion", max_parts=100)
    assert [s["set"] for s in found["sets"]] == ["9001-1"]

    done = _use("set_import", set_number="9001", file=str(source))
    assert (done["project"], done["bricks_count"], done["steps"]) == ("9001-1-camion-d-essai", 4, 2)
    assert done["inventory"]["status"] == "different"
    assert done["inventory"]["missing"][0] == "1× 3024 Plate 1 x 1, Light Gray"

    opened = _use("project_open", project=done["project"], include_bricks=True)
    assert opened["inventory"]["matched"] == 4
    assert "transform" not in opened["bricks"][0]
    assert len(opened["bricks"][3]["transform"]) == 12
    # Claude peut retoucher le set : la nouvelle version n'a plus de contrôle d'inventaire.
    built = _use("model_build", project=done["project"], bricks=opened["bricks"])
    assert built["version"] == 2
    store = Store(ready)
    versions = store.versions(done["project"])
    assert store.load_ldraw(versions[0]) == store.load_ldraw(versions[1])
    assert "inventory" not in _use("project_open", project=done["project"])


def test_api_gives_the_inventory_check(
    ready: Settings, library: LDrawLibrary, source: Path
) -> None:
    import_set("9001", Store(ready), library, file=source)
    client = TestClient(create_app(ready), base_url="http://127.0.0.1:8765")
    data = client.get("/api/projects/9001-1-camion-d-essai/versions/1").json()
    assert data["inventory"]["official"] == 6
    assert data["warnings"] == []


def test_booklet_of_a_set_in_one_call(
    ready: Settings, library: LDrawLibrary, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("scipy", "reportlab", "PIL"):
        pytest.importorskip(name)
    from typer.testing import CliRunner

    from brick_factory.cli import app

    # Le calcul se fait dans un autre programme, qui doit trouver la même bibliothèque.
    monkeypatch.setenv("BRICK_FACTORY_LDRAW_LIBRARY", str(library.root))

    def absent(number: str, model_name: str | None, cache: Path) -> omr.Found:
        raise NotFoundError("pas dans l'OMR")

    monkeypatch.setattr(omr, "fetch", absent)
    monkeypatch.setattr(
        manuals, "_transport", lambda: httpx.MockTransport(lambda _: httpx.Response(404))
    )
    assert _use("set_instructions", set_number="9001")["status"] == "not_found"

    # Avec un fichier, puis sans : le modèle importé sert encore.
    done = _use("set_instructions", set_number="9001", file=str(source))
    assert done["status"] == "ready", done
    assert Path(done["file"]).is_file()
    assert done["inventory"]["status"] == "different"
    store = Store(ready)
    model = store.load_model(store.version(done["project"]))
    edited = store.add_version(done["project"], model, model.to_ldraw(library))
    again = _use("set_instructions", set_number="9001-1")
    assert (again["project"], again["version"]) == (done["project"], edited.number)

    result = CliRunner().invoke(app, ["notice", "9001"])
    assert result.exit_code == 0, result.output
    assert f"v{edited.number:03d}-notice.pdf" in result.output
