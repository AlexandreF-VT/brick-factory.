"""Photos → objet 3D → briques, sans réseau : services imités, objets d'exemple."""

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

pytest.importorskip("scipy")
pytest.importorskip("trimesh")
pytest.importorskip("gradio_client")

from PIL import Image, ImageFilter

from brick_factory.config import Settings
from brick_factory.errors import BrickFactoryError, NotFoundError
from brick_factory.mcp_server.server import mcp
from brick_factory.sources import photo3d, reconstruct
from brick_factory.sources.photos import best_photo, check_photos, prepare
from brick_factory.sources.reconstruct import QuotaError, ServiceError, Trellis, Trellis2, Tripo
from tests.photo_fixture import FakeClient, glb, photo


def _quiet(_: str) -> None:
    pass


# --- Photos --------------------------------------------------------------------------


def test_sharp_photo_wins(tmp_path: Path) -> None:
    sharp = photo(tmp_path / "nette.jpg", quality=95)
    with Image.open(sharp) as image:
        image.filter(ImageFilter.GaussianBlur(9)).save(tmp_path / "floue.jpg")
        image.resize((300, 233)).save(tmp_path / "petite.png")
        image.point(lambda v: v // 8).save(tmp_path / "sombre.png")
    names = ("floue.jpg", "petite.png", "sombre.png", "nette.jpg")
    checks, sheet = check_photos([tmp_path / n for n in names])
    assert best_photo(checks).name == "nette.jpg"
    assert checks[3].notes == []
    assert any("floue" in n for n in checks[0].notes)
    assert any("petite" in n for n in checks[1].notes)
    assert "trop sombre" in checks[2].notes
    assert sheet.size == (1280, 320)


def test_copy_is_upright_and_has_no_hidden_data(tmp_path: Path) -> None:
    exif = Image.Exif()
    exif[0x0112] = 6  # appareil tourné
    exif[0x010F] = "Appareil"
    source = photo(tmp_path / "a.jpg", exif=exif)
    with Image.open(prepare(source, tmp_path / "copie.png")) as copy:
        assert copy.size == (700, 900)
        assert not copy.getexif()
        assert not copy.info
    with Image.open(prepare(source, tmp_path / "zone.png", (0, 0.5, 0.5, 1))) as part:
        assert part.size == (350, 450)
    with pytest.raises(BrickFactoryError, match="crop"):
        prepare(source, tmp_path / "x.png", (0.8, 0, 0.2, 1))


def test_photo_errors(tmp_path: Path) -> None:
    with pytest.raises(NotFoundError):
        check_photos([tmp_path / "absente.jpg"])
    (tmp_path / "texte.jpg").write_text("bonjour")
    with pytest.raises(BrickFactoryError, match="illisible"):
        check_photos([tmp_path / "texte.jpg"])
    with pytest.raises(BrickFactoryError, match="1 à 12"):
        check_photos([])


# --- Services ------------------------------------------------------------------------

STAGES = [
    f"{stage}_{key}"
    for stage in ("ss", "shape_slat", "tex_slat")
    for key in ("guidance_strength", "guidance_rescale", "sampling_steps", "rescale_t")
]


def _run(service: Any, client: FakeClient, photos: list[Path], out: Path) -> dict[str, Any]:
    service._connect = lambda _: client
    service.run(photos, out, 7, _quiet)
    assert client.calls[-1][0] == "fermé"
    return dict(client.calls)


def test_trellis2_in_one_call(tmp_path: Path) -> None:
    source, model = photo(tmp_path / "a.png"), glb(tmp_path / "recu.glb")
    client = FakeClient(
        {
            "start_session": ([], None),
            "preprocess_image": (["input"], str(source)),
            "start_generation": (["randomize_seed?", "seed?"], None),
            "generate_glb": (
                ["image", "seed?", "resolution?", *STAGES, "decimation_target?", "texture_size?"],
                {"value": str(model), "visible": True},
            ),
        }
    )
    calls = _run(Trellis2(), client, [source], tmp_path / "out.glb")
    assert (tmp_path / "out.glb").read_bytes() == model.read_bytes()
    assert calls["generate_glb"]["seed"] == 7
    assert calls["generate_glb"]["ss_guidance_strength"] == 7.5
    assert "start_session" in calls


def test_trellis2_in_two_calls(tmp_path: Path) -> None:
    source, model = photo(tmp_path / "a.png"), glb(tmp_path / "recu.glb")
    client = FakeClient(
        {
            "preprocess_image": (["image"], str(source)),
            "image_to_3d": (["image", "seed", "resolution", *STAGES], "<html>"),
            "extract_glb": (["decimation_target", "texture_size"], (str(model), str(model))),
        }
    )
    _run(Trellis2(), client, [source], tmp_path / "out.glb")
    assert (tmp_path / "out.glb").is_file()


def test_trellis_several_views(tmp_path: Path) -> None:
    views = [photo(tmp_path / f"{n}.png") for n in "abc"]
    model = glb(tmp_path / "recu.glb")
    cut = [{"image": str(p), "caption": None} for p in views]
    client = FakeClient(
        {
            "start_session": ([], None),
            "lambda": ([], None),
            "lambda_1": ([], None),
            "preprocess_images": (["images"], cut),
            "generate_and_extract_glb": (
                ["image", "multiimages", "seed", "ss_guidance_strength", "ss_sampling_steps",
                 "slat_guidance_strength", "slat_sampling_steps", "multiimage_algo",
                 "mesh_simplify", "texture_size"],
                ({"video": "x.mp4"}, str(model), str(model)),
            ),
        }
    )  # fmt: skip
    calls = _run(Trellis(), client, views, tmp_path / "out.glb")
    assert "lambda_1" in calls
    assert "lambda" not in calls
    assert len(calls["generate_and_extract_glb"]["multiimages"]) == 3


@pytest.mark.parametrize(
    ("text", "kind", "told"),
    [
        ("You have exceeded your GPU quota (240s requested vs. 120s left)", QuotaError, "HF_TOKEN"),
        ("401 Unauthorized", ServiceError, "jeton"),
        ("boom", ServiceError, "boom"),
    ],
)
def test_space_errors(tmp_path: Path, text: str, kind: type[Exception], told: str) -> None:
    client = FakeClient({"generate_glb": (["image"], RuntimeError(text))})
    with pytest.raises(kind, match=told):
        _run(Trellis2(), client, [photo(tmp_path / "a.png")], tmp_path / "out.glb")


def test_a_changed_space_is_explained(tmp_path: Path) -> None:
    client = FakeClient({"generate_glb": (["image", "poids"], None)})
    with pytest.raises(ServiceError, match="poids"):
        _run(Trellis2(), client, [photo(tmp_path / "a.png")], tmp_path / "out.glb")
    with pytest.raises(ServiceError, match="n'existe plus"):
        _run(Trellis2(), FakeClient({}), [tmp_path / "a.png"], tmp_path / "out.glb")


def test_tripo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    model = glb(tmp_path / "recu.glb").read_bytes()
    seen: list[Any] = []
    states = iter(["queued", "running", "success"])

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.host == "stockage.test":
            assert "authorization" not in request.headers
            return httpx.Response(200, content=model)
        assert request.headers["authorization"] == "Bearer cle"
        if request.url.path == "/v3/files":
            data: dict[str, Any] = {"file_token": f"f{len(seen)}"}
            seen.append("file")
        elif request.method == "POST":
            seen.append((request.url.path, json.loads(request.content)))
            data = {"task_id": "t1"}
        else:
            output = {"model_url": "https://stockage.test/m.glb"}
            data = {"status": next(states), "progress": 10, "output": output}
        return httpx.Response(200, json={"code": 0, "data": data})

    monkeypatch.setattr(reconstruct, "_transport", lambda: httpx.MockTransport(answer))
    monkeypatch.setattr(Tripo, "pause_s", 0)
    photos = [photo(tmp_path / f"{n}.png") for n in "ab"]
    Tripo("cle").run(photos, tmp_path / "out.glb", 3, _quiet)
    assert (tmp_path / "out.glb").read_bytes() == model
    path, body = seen[-1]
    assert path.endswith("multiview-to-model")
    assert body["inputs"] == [{"front": "f0"}, {"left": "f1"}]

    def refuse(_: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"code": 2010, "message": "not enough credit"})

    monkeypatch.setattr(reconstruct, "_transport", lambda: httpx.MockTransport(refuse))
    with pytest.raises(QuotaError, match="crédits"):
        Tripo("cle").run(photos[:1], tmp_path / "out.glb", 3, _quiet)


# --- De bout en bout ------------------------------------------------------------------


class _Service:
    """Service imité : échoue, ou rend une voiture."""

    max_photos = 1

    def __init__(self, name: str, works: bool, max_photos: int = 1) -> None:
        self.name, self.label, self.works = name, name.upper(), works
        self.max_photos = max_photos
        self.seen: list[int] = []

    def missing(self) -> str | None:
        return None

    def run(self, photos: Any, out: Path, seed: int, progress: Any) -> None:
        self.seen.append(len(photos))
        if not self.works:
            raise QuotaError(f"{self.label} : quota épuisé")
        glb(out)


def _use_services(monkeypatch: pytest.MonkeyPatch, *found: _Service) -> None:
    monkeypatch.setattr(photo3d, "services", lambda _: {s.name: s for s in found})


def _tool(tool: str, /, **arguments: Any) -> list[Any]:
    return list(asyncio.run(mcp.call_tool(tool, arguments)).content)  # type: ignore[union-attr]


def test_from_photos_to_bricks(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = _Service("trellis2", works=False), _Service("trellis", True, max_photos=6)
    _use_services(monkeypatch, first, second)
    photos = [photo(tmp_path / f"{n}.jpg") for n in "ab"]

    def run_now(settings: Settings, name: str, request: photo3d.Request) -> None:
        photo3d.reconstruct(settings, name, request, _quiet)

    monkeypatch.setattr(photo3d, "start", run_now)
    text, image = _tool("source_from_photos", name="Ma voiture", photos=[str(p) for p in photos])
    report = json.loads(text.text)
    assert (report["status"], report["service"], report["name"]) == (
        "ready",
        "TRELLIS",
        "ma-voiture",
    )
    assert any("quota" in w for w in report["warnings"])
    assert (first.seen, second.seen) == ([1], [2])
    assert image.mime_type == "image/jpeg"

    made = json.loads(_tool("model_generate", project="v", photos="Ma voiture", size=20)[0].text)
    assert set(made["colors"]) >= {"rouge", "noir"}
    assert made["check"]["status"] != "error"
    assert made["fidelity"] > 0.7
    # Un nouvel essai ne remplace pas l'ancien.
    photo3d.reconstruct(settings, "ma voiture", photo3d.Request(photos=photos), _quiet)
    assert photo3d.attempts(settings, "Ma voiture") == [1, 2]
    assert photo3d.load(settings, "Ma voiture", 1)[0].attempt == 1
    with pytest.raises(NotFoundError, match="essai 9"):
        photo3d.load(settings, "Ma voiture", 9)


def test_check_tool_shows_the_photos(tmp_path: Path) -> None:
    text, image = _tool("photos_check", photos=[str(photo(tmp_path / "a.jpg"))])
    assert json.loads(text.text)["best"] == 1
    assert image.type == "image"


def test_all_services_fail(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use_services(monkeypatch, _Service("trellis2", works=False))
    request = photo3d.Request(photos=[photo(tmp_path / "a.jpg")])
    with pytest.raises(BrickFactoryError, match="quota épuisé"):
        photo3d.reconstruct(settings, "x", request, _quiet)
    assert photo3d.status(settings, "x")["status"] == "none"
    with pytest.raises(NotFoundError):
        photo3d.load(settings, "x")


def test_choice_of_photos(settings: Settings, tmp_path: Path) -> None:
    photos = [photo(tmp_path / f"{n}.jpg") for n in "abc"]
    with pytest.raises(BrickFactoryError, match="TRIPO_API_KEY"):
        photo3d.plan(settings, photo3d.Request(photos=photos, service="tripo"))
    with pytest.raises(BrickFactoryError, match="que 3"):
        photo3d.plan(settings, photo3d.Request(photos=photos, main=4))
    with pytest.raises(BrickFactoryError, match="inconnu"):
        photo3d.plan(settings, photo3d.Request(photos=photos, service="autre"))
    tries, _ = photo3d.plan(settings, photo3d.Request(photos=photos, main=2))
    assert [(s.name, [p.name for p in used]) for s, used in tries] == [
        ("trellis2", ["b.jpg"]),
        ("trellis", ["b.jpg", "a.jpg", "c.jpg"]),
    ]


def test_background_job_reports_its_failure(settings: Settings, tmp_path: Path) -> None:
    root = photo3d.folder(settings, "x")
    root.mkdir(parents=True)
    (root / "travail.log").write_text("  connexion\nTRELLIS.2 : quota épuisé\n")
    found = photo3d.status(settings, "x")
    assert (found["status"], found["error"]) == ("failed", "TRELLIS.2 : quota épuisé")
