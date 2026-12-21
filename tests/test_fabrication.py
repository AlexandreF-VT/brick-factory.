from pathlib import Path

import pytest

from brick_factory.geometry.fabrication import (
    NOMINAL_FAB,
    CalibrationProfile,
    FabricationParams,
    Offsets,
    load_calibration,
    resolve,
    save_calibration,
)


def test_nominal_is_nominal() -> None:
    assert NOMINAL_FAB.is_nominal
    assert NOMINAL_FAB.xy_scale == 1.0
    assert not NOMINAL_FAB.with_offsets(stud=0.05).is_nominal


def test_shrink_scale_compensates() -> None:
    fab = FabricationParams(xy_shrink_percent=0.5)
    # Une pièce agrandie de xy_scale puis rétrécie de 0,5 % retrouve sa cote.
    assert 100 * fab.xy_scale * (1 - 0.005) == pytest.approx(100)


def test_with_offsets_keeps_others() -> None:
    fab = FabricationParams(offsets=Offsets(tube=-0.05)).with_offsets(stud=0.025)
    assert fab.offsets.stud == 0.025
    assert fab.offsets.tube == -0.05


def test_unknown_offset_rejected() -> None:
    with pytest.raises(ValueError):
        Offsets(wrong=1.0)  # type: ignore[call-arg]


def test_calibration_round_trip(tmp_path: Path) -> None:
    profile = CalibrationProfile(
        id="bambu_x2d__0.4__abs_test__rouge",
        printer="bambu_x2d",
        nozzle_mm=0.4,
        filament="abs_test",
        color="rouge",
        fabrication=FabricationParams(
            offsets=Offsets(stud=0.05, tube=-0.025),
            xy_shrink_percent=0.6,
            source='essai "M1"',
        ),
    )
    path = save_calibration(profile, tmp_path / "p.toml")
    assert load_calibration(path) == profile
    assert resolve(calibration=path).offsets.stud == 0.05


def test_resolve_defaults(repo_root: Path) -> None:
    assert resolve(nominal=True) is NOMINAL_FAB
    fab = resolve(profiles_dir=repo_root / "profiles")
    assert fab.source == "filament:abs_generic"
    assert fab.xy_shrink_percent > 0
