from brick_factory import doctor
from brick_factory.config import Settings


def test_run_checks_covers_everything(settings: Settings) -> None:
    checks = doctor.run_checks(settings)
    names = {c.name for c in checks}
    assert {"Python", "mcp", "fastapi", "Bambu Studio", "LPub3D", "Clé API Rebrickable"} <= names
    by_name = {c.name: c for c in checks}
    assert by_name["mcp"].status is doctor.Status.OK
    assert by_name["Clé API Rebrickable"].status is doctor.Status.MISSING


def test_summary_is_json_friendly(settings: Settings) -> None:
    report = doctor.summary(doctor.run_checks(settings))
    assert report["total"] == len(report["checks"])  # type: ignore[arg-type]
    assert "Clé API Rebrickable" in report["missing"]  # type: ignore[operator]
    assert all(isinstance(c["status"], str) for c in report["checks"])  # type: ignore[attr-defined, union-attr]
