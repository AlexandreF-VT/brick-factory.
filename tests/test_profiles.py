from pathlib import Path

from brick_factory.fabrication.profiles import list_profiles, load_filament, load_printer


def test_x2d_profile(repo_root: Path) -> None:
    profile = load_printer("bambu_x2d", repo_root / "profiles")
    assert (profile.build_volume_mm.x, profile.build_volume_mm.y) == (256, 256)
    assert profile.build_volume_mm.z == 260


def test_abs_profile(repo_root: Path) -> None:
    profile = load_filament("abs_generic", repo_root / "profiles")
    assert profile.material == "ABS"
    assert 0.5 <= profile.shrinkage.xy_percent <= 0.8
    assert profile.temperatures_c.chamber <= 65


def test_list_profiles(repo_root: Path) -> None:
    assert "bambu_x2d" in list_profiles("printers", repo_root / "profiles")
    assert "abs_generic" in list_profiles("filaments", repo_root / "profiles")
