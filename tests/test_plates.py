"""Plateaux : sens d'impression, rangement, fichiers, découpe et stock."""

import json
import os
import zipfile
from pathlib import Path

import pytest

from brick_factory.config import Settings, get_settings
from brick_factory.errors import BrickFactoryError
from brick_factory.fabrication import build as fabrication
from brick_factory.fabrication import slicing
from brick_factory.fabrication.planning import MARGIN_MM, SPACING_MM, Options, pack, spares
from brick_factory.fabrication.presets import PresetLibrary
from brick_factory.fabrication.profiles import load_filament, load_printer
from brick_factory.fabrication.slicing import read_report
from brick_factory.project import quality
from brick_factory.project.hashing import file_sha256
from brick_factory.project.model import Brick, place
from brick_factory.project.prints import set_stock
from brick_factory.project.store import Store, Version

from .slicer_fixture import FILAMENT, PROCESS, install

BED = (256.0, 256.0, 260.0)


@pytest.fixture
def slicer(tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "logiciel"
    folder.mkdir()
    monkeypatch.setenv("BRICK_FACTORY_BAMBU_STUDIO", str(install(folder)))
    get_settings.cache_clear()
    return folder


@pytest.fixture
def project(slicer: Path) -> tuple[Store, Version]:
    pytest.importorskip("cadquery")
    pytest.importorskip("trimesh")
    store = Store(get_settings())
    store.create_project("Tour")
    bricks = [
        Brick(part="3001", color="rouge"),
        Brick(part="3003", color="jaune", z=3, step=2),
        Brick(part="3024", color="rouge", z=6, step=3),
    ]
    model = place("Tour", bricks)
    return store, store.add_version("tour", model, model.to_ldraw())


# --- Rangement --------------------------------------------------------------------------


def test_parts_never_touch_nor_leave_the_bed() -> None:
    sizes = [(8.0 * (1 + n % 7), 8.0 * (1 + n % 3), 10.0) for n in range(50)]
    places = pack(sizes, BED)
    assert places is not None
    boxes = [
        (x - w / 2, y - d / 2, x + w / 2, y + d / 2)
        for (x, y), (w, d, _) in zip(places, sizes, strict=True)
    ]
    slack = 0.01
    for left, bottom, right, top in boxes:
        assert min(left, bottom) >= MARGIN_MM - slack
        assert max(right, top) <= 256 - MARGIN_MM + slack
    for n, a in enumerate(boxes):
        for b in boxes[n + 1 :]:
            gap = max(b[0] - a[2], a[0] - b[2], b[1] - a[3], a[1] - b[3])
            assert gap >= SPACING_MM - slack


def test_full_bed_is_refused() -> None:
    assert pack([(60.0, 60.0, 5.0)] * 20, BED) is None


def test_spares_only_for_small_parts() -> None:
    assert spares((32, 16, 11), 100) == 0
    assert spares((16, 8, 5), 4) == 0
    assert spares((16, 8, 5), 100) == 5
    assert spares((8, 8, 5), 1) == 1


# --- Sens d'impression --------------------------------------------------------------------


def test_orientation() -> None:
    trimesh = pytest.importorskip("trimesh")
    pytest.importorskip("manifold3d")
    from brick_factory.fabrication.orientation import choose_pose

    def box(size: tuple[float, float, float], at: tuple[float, float, float]) -> object:
        made = trimesh.creation.box(size)
        made.apply_translation(at)
        return made

    column, roof = box((8, 8, 20), (0, 0, 10)), box((30, 8, 4), (0, 0, 22))
    tee = trimesh.boolean.union([column, roof])
    upright = choose_pose(tee, keep_upright=True)
    best = choose_pose(tee, keep_upright=False)
    assert upright.supports and not best.supports
    # Un pont entre deux appuis se passe de support.
    legs = [box((6, 8, 10), (x, 0, 5)) for x in (-9, 9)]
    bridge = trimesh.boolean.union([*legs, box((24, 8, 3), (0, 0, 11.5))])
    assert not choose_pose(bridge, keep_upright=True).supports


# --- Profils et découpe --------------------------------------------------------------------


def test_presets_are_flattened(slicer: Path) -> None:
    library = PresetLibrary(slicer / "resources" / "profiles" / "BBL")
    process = library.load("process", PROCESS)
    assert (process["wall_loops"], process["layer_height"]) == ("2", "0.12")
    filament = library.load("filament", FILAMENT)
    assert filament["start"] == "M140"
    assert "inherits" not in filament and "include" not in filament
    with pytest.raises(BrickFactoryError, match="introuvable"):
        library.load("process", "inconnu")


def test_repository_profiles_name_their_presets() -> None:
    printer, filament = load_printer("bambu_x2d"), load_filament("abs_generic")
    assert set(printer.slicer.process) == {"0.08", "0.12", "0.16", "0.20"}
    # Déjà corrigés dans nos maillages : jamais deux fois.
    assert filament.slicer.process["elefant_foot_compensation"] == 0
    assert filament.slicer.filament["filament_shrink"] == "100%"


@pytest.mark.parametrize(
    ("info", "reason"),
    [
        ("<config/>", "0 plateau"),
        ("<config><plate/></config>", "incomplet"),
        (
            '<config><plate><metadata key="prediction" value="1"/><metadata key="weight" '
            'value="1"/><metadata key="outside" value="true"/></plate></config>',
            "sort du plateau",
        ),
    ],
)
def test_bad_reports_are_refused(tmp_path: Path, info: str, reason: str) -> None:
    path = tmp_path / "p.gcode.3mf"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("Metadata/slice_info.config", info)
        archive.writestr("Metadata/plate_1.gcode", "")
    with pytest.raises(BrickFactoryError, match=reason):
        read_report(path)


# --- Du modèle aux plateaux découpés -------------------------------------------------------


def test_model_to_sliced_plates(project: tuple[Store, Version], slicer: Path) -> None:
    store, version = project
    plan = fabrication.make(store, version, None)
    # Une couleur par plateau, dans l'ordre du montage ; une rechange pour la petite plaque.
    assert [p.color_name for p in plan.plates] == ["rouge", "jaune"]
    assert plan.plates[0].parts() == {"3001": 1, "3024": 2}
    assert [i.spare for i in plan.plates[0].items] == [False, False, True]
    assert any("calibrés" in w for w in plan.warnings)
    first = Path(plan.plates[0].file).read_bytes()

    plan = fabrication.slice_all(store, version)
    cut = plan.plates[0].sliced
    assert cut is not None
    assert (cut.seconds, cut.grams, cut.slicer) == (3600, 12.5, "Bambu Studio")
    assert cut.warnings == ["plateau plus chaud que ne le supporte le filament"]
    seen = json.loads((slicer / "seen.json").read_text())
    assert seen["process"]["wall_loops"] == "3"
    assert seen["process"]["brim_type"] == ["auto_brim", "auto_brim"]
    assert seen["process"]["enable_support"] == "0"
    assert seen["filament"]["filament_shrink"] == ["100%", "100%"]
    for option in ("--arrange", "--orient"):
        assert seen["arguments"][seen["arguments"].index(option) + 1] == "0"

    summary = fabrication.summary(store, version, plan)
    assert (summary["plates_sliced"], summary["total_duration"]) == (2, "2 h 00")
    parts = (fabrication.folder(store, version) / fabrication.PARTS_FILE).read_text("utf-8-sig")
    assert "3024;Plaque 1×1;rouge;2;1;1" in parts

    # Le même plan donne les mêmes fichiers, et efface l'ancienne découpe.
    again = fabrication.make(store, version, None)
    assert Path(again.plates[0].file).read_bytes() == first
    assert again.plates[0].sliced is None
    assert not list(fabrication.folder(store, version).glob("*.gcode.3mf"))


def test_fine_nozzle_uses_its_own_presets(
    project: tuple[Store, Version], slicer: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, version = project
    plan = fabrication.make(store, version, None, Options(nozzle=0.2, layer_height=0.08))
    assert any("0,2 mm" in w for w in plan.warnings)
    plan = fabrication.slice_all(store, version, [1])
    assert plan.plates[0].sliced is not None, plan.plates[0].error
    seen = json.loads((slicer / "seen.json").read_text())
    assert seen["machine"]["nozzle"] == ["0.2"]
    assert (seen["process"]["layer_height"], seen["process"]["wall_loops"]) == ("0.08", "6")
    # Des parois ajoutées par le suivi de qualité gardent leur épaisseur.
    monkeypatch.setattr(quality, "tuning", lambda _: quality.Tuning({"fragile": 1}))
    fabrication.slice_all(store, version, [2])
    seen = json.loads((slicer / "seen.json").read_text())
    assert seen["process"]["wall_loops"] == "8"


def test_slicer_failure_and_modified_plate(project: tuple[Store, Version], slicer: Path) -> None:
    store, version = project
    fabrication.make(store, version, None)
    (slicer / "fail").touch()
    plan = fabrication.slice_all(store, version, [1])
    assert "plate is empty" in plan.plates[0].error
    (slicer / "fail").unlink()
    Path(plan.plates[0].file).write_bytes(b"autre chose")
    plan = fabrication.slice_all(store, version)
    assert "a changé" in plan.plates[0].error
    assert plan.plates[1].sliced is not None


def test_stock_limit_and_missing_slicer(
    project: tuple[Store, Version], monkeypatch: pytest.MonkeyPatch
) -> None:
    store, version = project
    set_stock(store, "part", "3001", 4, 5)
    plan = fabrication.make(
        store, version, None, Options(use_stock=True, spares=False, max_pieces=1)
    )
    assert (plan.from_stock, [p.parts() for p in plan.plates]) == (1, [{"3003": 1}, {"3024": 1}])
    monkeypatch.setattr("brick_factory.fabrication.slicing.find_tool", lambda *_: None)
    with pytest.raises(BrickFactoryError, match="Bambu Studio introuvable"):
        fabrication.slice_all(store, version)


def test_changed_version_is_refused(project: tuple[Store, Version]) -> None:
    store, version = project
    fabrication.make(store, version, None)
    with next(store.version_dir(version.project_id, version.number).glob("*.ldr")).open(
        "a"
    ) as handle:
        handle.write("0 retouche\n")
    with pytest.raises(BrickFactoryError, match="ont changé"):
        fabrication.make(store, version, None)


def test_duration() -> None:
    assert [fabrication.duration(s) for s in (10, 3000, 6720, 100_000)] == [
        "1 min", "50 min", "1 h 52", "1 j 3 h",
    ]  # fmt: skip


def test_ratings_reach_the_slicer(
    project: tuple[Store, Version], slicer: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    store, version = project
    base = fabrication.make(store, version, None)
    assert (base.fit_level, base.fit_base != "") == (0, True)
    found = quality.Tuning({"decolle": 2, "fils": 1}, {base.fit_base: -2})
    monkeypatch.setattr(quality, "tuning", lambda _: found)
    plan = fabrication.make(store, version, None)
    assert plan.fit_level == -2 and plan.fabrication is not None
    assert plan.fabrication.offsets.stud == -0.02
    plan = fabrication.slice_all(store, version, [1])
    cut = plan.plates[0].sliced
    assert cut is not None and cut.tuning == {"decolle": 2, "fils": 1}
    seen = json.loads((slicer / "seen.json").read_text())
    assert seen["process"]["brim_type"] == ["outer_only", "outer_only"]
    assert seen["process"]["wall_loops"] == "3"
    assert seen["filament"]["nozzle_temperature"] == "265"
    assert seen["filament"]["textured_plate_temp"] == "95"


def test_unchanged_plates_are_not_sliced_twice(
    project: tuple[Store, Version], slicer: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, version = project
    seen = slicer / "seen.json"

    def cut_again(numbers: list[int] | None = None) -> bool:
        """Refait les plateaux et les découpe : le logiciel a-t-il servi ?"""
        seen.unlink(missing_ok=True)
        fabrication.make(store, version, None)
        found = fabrication.slice_all(store, version, numbers)
        plate = found.plates[0]
        assert plate.sliced is not None, plate.error
        assert file_sha256(Path(plate.sliced.file)) == plate.sliced.sha256
        assert (plate.sliced.seconds, plate.sliced.grams) == (3600, 12.5)
        return seen.exists()

    assert cut_again()
    assert not cut_again()
    # Un réglage, le logiciel ou un fichier gardé abîmé : on redécoupe.
    monkeypatch.setattr(quality, "tuning", lambda _: quality.Tuning({"fragile": 1}))
    assert cut_again([1])
    assert not cut_again([1])
    program = slicer / "bin" / "bambu-studio"
    program.write_text(program.read_text() + "\n# mise à jour\n")
    assert cut_again([1])
    kept = list((store.settings.cache_dir / "decoupes").glob("*.3mf"))
    for path in kept:
        path.write_bytes(b"abime")
    assert cut_again([1])
    # La place est limitée : les plus anciennes partent.
    monkeypatch.setattr(slicing, "MAX_KEPT", 0)
    monkeypatch.setattr(quality, "tuning", lambda _: quality.Tuning({"fragile": 2}))
    assert cut_again([1])
    assert not list((store.settings.cache_dir / "decoupes").glob("*.3mf"))


def test_profile_is_read_again_when_it_changes(tmp_path: Path) -> None:
    source = get_settings().profiles_dir / "filaments" / "abs_generic.toml"
    copy = tmp_path / "filaments" / "abs_generic.toml"
    copy.parent.mkdir()
    copy.write_bytes(source.read_bytes())
    first = load_filament("abs_generic", tmp_path)
    first.slicer.process["elefant_foot_compensation"] = 9  # sans effet sur la lecture suivante
    assert load_filament("abs_generic", tmp_path).slicer.process["elefant_foot_compensation"] == 0
    copy.write_text(copy.read_text().replace(f'"{first.name}"', '"Autre"'))
    os.utime(copy, ns=(1, 1))
    assert load_filament("abs_generic", tmp_path).name == "Autre"
