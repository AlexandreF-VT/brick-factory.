"""Calibration assistée : des notes au réglage, et du réglage aux plateaux suivants."""

import shutil
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from brick_factory.api.app import create_app
from brick_factory.calibration import assist
from brick_factory.calibration.assist import FEELS, Rating
from brick_factory.calibration.fit import Verdict, fit, isotonic, shrink_percent
from brick_factory.checks.report import check_version
from brick_factory.config import REPO_ROOT, Settings, get_settings
from brick_factory.errors import BrickFactoryError
from brick_factory.fabrication import build as fabrication
from brick_factory.fabrication.planning import Options
from brick_factory.geometry.fabrication import load_calibration
from brick_factory.project.store import Store, Version

VIEWER = {"X-Brick-Factory": "viewer"}
_NAMES = {level: name for name, level in FEELS.items()}


@pytest.fixture
def store(settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Store:
    """Profils copiés : un essai ne doit pas écrire dans ceux du dépôt."""
    shutil.copytree(REPO_ROOT / "profiles", tmp_path / "profiles")
    monkeypatch.setenv("BRICK_FACTORY_PROFILES_DIR", str(tmp_path / "profiles"))
    monkeypatch.setattr(assist, "_launch", lambda store, version: None)
    get_settings.cache_clear()
    return Store(get_settings())


def _rate_all(store: Store, version: Version, best: float, variable: str = "stud") -> Any:
    """Note une série comme le ferait quelqu'un dont le réglage parfait est ``best``."""
    run = assist.load_run(store, version)
    given = [
        Rating(code=c.code, feel=_NAMES[max(-2, min(2, round((c.offset - best) / 0.03)))])
        for c in run.coupons
        if c.variable == variable
    ]
    return assist.rate(store, version, given)


def _line(report: dict[str, Any], variable: str) -> dict[str, Any]:
    return next(s for s in report["series"] if s["variable"] == variable)


# --- Calcul ----------------------------------------------------------------------------


def test_isotonic_never_goes_down() -> None:
    assert isotonic([-2, 0, -1, 2]) == [-2.0, -0.5, -0.5, 2.0]
    assert isotonic([2, 1, 0]) == [1.0, 1.0, 1.0]


def test_fit_takes_the_middle_of_the_good_range() -> None:
    points = [(-0.1, -2), (-0.05, -1), (0.0, 0), (0.025, 0), (0.05, 0), (0.1, 2)]
    assert fit(points).verdict is Verdict.FOUND
    assert fit(points).offset == 0.025
    assert fit(points[::-1]).offset == 0.025


def test_fit_between_two_defects() -> None:
    assert fit([(-0.1, -2), (0.0, -1), (0.1, 1)]).offset == 0.05
    assert fit([(-0.1, -2), (0.0, -1), (0.1, 2)]).offset == 0.033


def test_fit_out_of_range_and_missing() -> None:
    assert fit([(0.0, -1), (0.1, -1)]).verdict is Verdict.MISSING
    loose = fit([(-0.1, -2), (0.0, -2), (0.1, -1)])
    assert (loose.verdict, loose.offset) == (Verdict.TOO_LOOSE, 0.1)
    tight = fit([(-0.1, 1), (0.0, 2), (0.1, 2)])
    assert (tight.verdict, tight.offset) == (Verdict.TOO_TIGHT, -0.1)


def test_fit_flags_the_note_that_contradicts_the_others() -> None:
    points = [(-0.1, -2), (-0.05, 2), (0.0, -1), (0.05, 0), (0.1, 1), (0.15, 2)]
    found = fit(points)
    assert found.doubtful == [1]
    assert found.offset == 0.05  # comme si elle n'avait pas été notée
    # Deux notes qui se contredisent sans qu'on sache laquelle est fausse : on garde les deux.
    unsure = fit([(-0.1, -2), (-0.05, 1), (0.0, -1), (0.05, 1), (0.1, 2)])
    assert unsure.doubtful == [1, 2]


def test_shrink_adds_what_was_already_compensated() -> None:
    assert shrink_percent([(127.8, 127.8)], 0.65) == 0.65
    assert shrink_percent([(100.0, 99.8)], 0.65) == pytest.approx(0.849, abs=1e-3)
    assert shrink_percent([], 0.65) is None


# --- Parcours ----------------------------------------------------------------------------


def test_notes_correct_the_profile(store: Store) -> None:
    version = assist.start(store, "M1", "rouge")
    assert version.project_id == "calibration-m1"
    assert len(assist.load_run(store, version).coupons) == 30  # tenons en haut seulement
    assert check_version(store, version).status == "loose"
    report = _rate_all(store, version, best=0.05)
    assert _line(report, "stud")["offset"] == pytest.approx(0.05, abs=0.013)
    assert _line(report, "tube")["verdict"] == "missing"
    assert report["profile"]["ready"] and not report["profile"]["active"]
    assert report["next"] is None  # les autres séries ne sont pas notées
    for variable in ("tube", "pin", "rib"):
        report = _rate_all(store, version, 0.0, variable)
    assert report["next"]["fine"] is True


def test_next_plate_is_centered_on_what_was_found(store: Store) -> None:
    first = assist.start(store, "M1", "rouge")
    found = _line(_rate_all(store, first, best=0.05), "stud")["offset"]
    fine = assist.start(store, "M1", "rouge", fine=True)
    studs = [c.offset for c in assist.load_run(store, fine).coupons if c.variable == "stud"]
    assert len(studs) == 5
    assert studs[2] == pytest.approx(found)
    assert studs[1] - studs[0] == pytest.approx(0.01)
    # Un autre ABS repart de zéro.
    other = assist.load_run(store, assist.start(store, "M1", "bleu"))
    assert other.centers["stud"] == 0.0


def test_changing_or_erasing_a_note_changes_the_result(store: Store) -> None:
    version = assist.start(store, "M1", "rouge")
    _rate_all(store, version, best=0.05)
    before = _line(assist.describe(store, version), "stud")["offset"]
    after = _line(_rate_all(store, version, best=-0.05), "stud")["offset"]
    assert after < before
    report = assist.rate(store, version, [Rating(code=f"S{i}") for i in range(1, 10)])
    assert _line(report, "stud")["rated"] == 0
    assert not report["profile"]["ready"]


def test_bad_notes_are_refused(store: Store) -> None:
    version = assist.start(store, "M3", "rouge")
    with pytest.raises(BrickFactoryError, match="inconnue"):
        assist.rate(store, version, [Rating(code="Z9", feel="parfait")])
    with pytest.raises(BrickFactoryError, match="à vérifier"):
        assist.rate(store, version, [Rating(code="L1", length_mm=12.7)])
    with pytest.raises(BrickFactoryError, match="ressenti"):
        assist.rate(store, version, [Rating(code="B1", length_mm=16.0)])
    # Une seule mauvaise ligne : rien n'est enregistré.
    with pytest.raises(BrickFactoryError):
        assist.rate(store, version, [Rating(code="B1", feel="parfait"), Rating(code="Z9")])
    assert assist.ratings(store, version) == {}


def test_measured_shrink(store: Store) -> None:
    version = assist.start(store, "M3", "rouge")
    report = assist.rate(store, version, [Rating(code="L1", length_mm=127.6, width_mm=15.7)])
    assert _line(report, "shrink")["verdict"] == "found"
    assert report["profile"]["shrink_percent"] == pytest.approx(0.65 + 0.156, abs=0.01)


def test_repeatability(store: Store) -> None:
    version = assist.start(store, "M4", "rouge")
    codes = [c.code for c in assist.load_run(store, version).coupons]
    assert len(codes) == 20
    good = assist.rate(store, version, [Rating(code=c, feel="parfait") for c in codes])
    assert _line(good, "repeat")["verdict"] == "found" and good["next"] is None
    bad = assist.rate(store, version, [Rating(code=c, feel="trop_serre") for c in codes[:6]])
    assert _line(bad, "repeat")["verdict"] == "uneven"
    assert bad["next"]["model"] == "M1"


# --- Mise en service ------------------------------------------------------------------------


def test_simulated_coupons_never_change_real_settings(store: Store) -> None:
    version = assist.start(store, "M1", "rouge")
    with pytest.raises(BrickFactoryError, match="pas encore assez"):
        assist.apply(store, version, really_printed=True)
    _rate_all(store, version, best=0.05)
    with pytest.raises(BrickFactoryError, match="réellement imprimé"):
        assist.apply(store, version, really_printed=False)
    assert store.active_calibration() is None
    assert fabrication.calibration_for(store, Options()) is None


def test_active_profile_follows_the_notes(store: Store) -> None:
    version = assist.start(store, "M1", "rouge")
    _rate_all(store, version, best=0.05)
    report = assist.apply(store, version, really_printed=True)
    assert report["profile"]["active"]
    profile = fabrication.calibration_for(store, Options())
    assert profile is not None and profile.color == "rouge"
    assert profile.fabrication.offsets.stud == _line(report, "stud")["offset"]
    # Une note corrigée corrige le réglage en service, sans autre geste.
    changed = _rate_all(store, version, best=-0.05)
    path = store.settings.profiles_dir / "calibrations" / f"{profile.id}.toml"
    assert load_calibration(path).fabrication.offsets.stud == _line(changed, "stud")["offset"]
    assert fabrication.calibration_for(store, Options(calibration="aucun")) is None
    assist.unapply(store)
    assert fabrication.calibration_for(store, Options()) is None


def test_ordinary_plates_are_refused_for_coupons(store: Store) -> None:
    version = assist.start(store, "M1", "rouge")
    with pytest.raises(BrickFactoryError, match="calibration_start"):
        fabrication.make(store, version, None)


def test_api(store: Store) -> None:
    client = TestClient(create_app(store.settings), base_url="http://127.0.0.1")
    url = "/api/workshop/calibration"
    assert client.post(url, json={"model": "M1"}).status_code == 403
    made = client.post(url, json={"model": "M1", "color": 4}, headers=VIEWER).json()
    assert made["work"]["status"] == "failed"  # préparation neutralisée dans ce test
    run = f"{url}/{made['project']}/{made['version']}"
    body = {"ratings": [{"code": "s5", "feel": "parfait"}]}
    assert client.post(f"{run}/ratings", json=body).status_code == 403
    assert client.post(f"{run}/ratings", json=body, headers=VIEWER).status_code == 200
    assert client.get(run).json()["series"][0]["coupons"][4]["feel"] == "parfait"
    assert client.post(f"{run}/apply", json={}, headers=VIEWER).status_code == 400
    assert client.get(url).json()["runs"][0]["rated"] == 1
    assert client.post(url, json={"model": "M9"}, headers=VIEWER).status_code == 400


@pytest.mark.heavy
def test_prepared_plate(store: Store) -> None:
    pytest.importorskip("cadquery")
    version = assist.start(store, "M1", "rouge", fine=True)
    plan = assist.prepare(store, version)
    assert len(plan.plates) == 1
    plate = plan.plates[0]
    assert {i.part for i in plate.items} == {
        f"eprouvette:{letter}{i}" for letter in "STPR" for i in range(1, 6)
    }
    assert Path(plate.file).is_file() and not plate.supports
    assert fabrication.load(store, version) == plan
