from pathlib import Path

import pytest

from brick_factory import doctor
from brick_factory.config import Settings


def test_run_checks_covers_everything(settings: Settings) -> None:
    checks = doctor.run_checks(settings)
    names = {c.name for c in checks}
    assert {"Python", "mcp", "fastapi", "Bambu Studio", "LPub3D", "Clé API Rebrickable"} <= names
    by_name = {c.name: c for c in checks}
    assert by_name["mcp"].status is doctor.Status.OK
    assert by_name["Clé API Rebrickable"].status is doctor.Status.MISSING


def test_rebrickable_catalog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from rebrickable.config import Config

    config = Config(database_path=tmp_path / "catalog.sqlite", cache_path=tmp_path)
    monkeypatch.setattr(Config, "load", lambda: config)
    assert "bf setup catalog" in doctor._check_catalog().detail
    (tmp_path / ".catalog-active.json").write_text("{}")
    assert doctor._check_catalog().status is doctor.Status.OK


def test_summary_is_json_friendly(settings: Settings) -> None:
    report = doctor.summary(doctor.run_checks(settings))
    assert report["total"] == len(report["checks"])  # type: ignore[arg-type]
    assert "Clé API Rebrickable" in report["missing"]  # type: ignore[operator]
    assert all(isinstance(c["status"], str) for c in report["checks"])  # type: ignore[attr-defined, union-attr]


def test_ldraw_library_found_in_pyldraw_layout(settings: Settings, tmp_path: Path) -> None:
    # pyldraw3 décompresse complete.zip dans <chemin configuré>/ldraw/{parts,p}
    configured = tmp_path / "complete"
    for sub in ("parts", "p"):
        (configured / "ldraw" / sub).mkdir(parents=True)
    checks = doctor.run_checks(settings.model_copy(update={"ldraw_library": configured}))
    library = next(c for c in checks if c.name == "Bibliothèque LDraw")
    assert library.status is doctor.Status.OK
    assert library.detail == str(configured / "ldraw")


def test_ldraw_library_missing(settings: Settings, tmp_path: Path) -> None:
    checks = doctor.run_checks(settings.model_copy(update={"ldraw_library": tmp_path / "vide"}))
    library = next(c for c in checks if c.name == "Bibliothèque LDraw")
    assert library.status is doctor.Status.MISSING
