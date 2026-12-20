from pathlib import Path

from brick_factory.project.hashing import (
    directory_digest,
    file_sha256,
    manifest,
    manifest_digest,
)


def _write(root: Path, name: str, content: bytes) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def test_file_sha256_known_value(tmp_path: Path) -> None:
    path = _write(tmp_path, "a.txt", b"abc")
    assert file_sha256(path) == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_manifest_uses_relative_posix_paths(tmp_path: Path) -> None:
    paths = [_write(tmp_path, "plates/p1.3mf", b"1"), _write(tmp_path, "model.ldr", b"2")]
    entries = manifest(paths, tmp_path)
    assert list(entries) == ["model.ldr", "plates/p1.3mf"]


def test_digest_changes_when_one_byte_changes(tmp_path: Path) -> None:
    _write(tmp_path, "plate.3mf", b"version 1")
    before = directory_digest(tmp_path)
    _write(tmp_path, "plate.3mf", b"version 2")
    assert directory_digest(tmp_path) != before


def test_digest_changes_when_file_renamed(tmp_path: Path) -> None:
    path = _write(tmp_path, "a.3mf", b"x")
    before = directory_digest(tmp_path)
    path.rename(tmp_path / "b.3mf")
    assert directory_digest(tmp_path) != before


def test_manifest_digest_order_independent() -> None:
    a = {"x": "1" * 64, "y": "2" * 64}
    b = {"y": "2" * 64, "x": "1" * 64}
    assert manifest_digest(a) == manifest_digest(b)
