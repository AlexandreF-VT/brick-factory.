from pathlib import Path

import pytest

from brick_factory.project.model import Brick, place
from brick_factory.sources.ldraw_geometry import LDrawLibrary
from brick_factory.sources.ldraw_pack import pack


def _library(root: Path) -> LDrawLibrary:
    for sub in ("parts", "parts/s", "p"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    (root / "parts/3001.dat").write_text(
        "0 Brick 2 x 4\n0 !LDRAW_ORG Part\n0 BFC CERTIFY CCW\n"
        "1 16 0 0 0 1 0 0 0 1 0 0 0 1 s\\3001S01.dat\n"
        "1 16 0 0 0 1 0 0 0 1 0 0 0 1 absent.dat\n"
    )
    (root / "parts/s/3001s01.dat").write_text(
        "0 !LDRAW_ORG Subpart\n0 // commentaire\n3 16 0 0 0 1 0 0 0 1 0\n"
    )
    return LDrawLibrary(root)


def test_pack_embeds_each_file_once(tmp_path: Path) -> None:
    model = place("x", [Brick(part="3001"), Brick(part="3001", z=3)])
    result = pack(model.to_ldraw(), _library(tmp_path), tmp_path)
    files = [line for line in result.text.splitlines() if line.startswith("0 FILE")]
    assert sorted(files) == [
        "0 FILE 3001.dat",
        "0 FILE absent.dat",
        "0 FILE model.ldr",
        "0 FILE parts/s/3001s01.dat",
    ]
    assert files[0] == "0 FILE model.ldr"
    assert "commentaire" not in result.text
    assert "0 !COLOUR Red CODE 4" in result.text
    assert result.warnings == ["sous-fichier LDraw introuvable : absent.dat"]


@pytest.mark.heavy
def test_pack_without_library_draws_our_part() -> None:
    pytest.importorskip("cadquery")
    result = pack(place("x", [Brick(part="3001")]).to_ldraw())
    assert result.warnings == []
    assert result.text.count("\n3 16 ") > 100
    assert result.text.count("\n2 24 ") > 50


def test_low_resolution_primitives_are_found(tmp_path: Path) -> None:
    library = _library(tmp_path)
    (tmp_path / "p/8").mkdir()
    (tmp_path / "p/8/4-4cyli.dat").write_text("0 !LDRAW_ORG 8_Primitive\n")
    assert library.find("8\\4-4cyli.dat").name == "4-4cyli.dat"


def test_subpart_used_alone_is_a_part(tmp_path: Path) -> None:
    # D'anciens modèles posent des segments de tuyau, que LDraw classe en sous-pièces :
    # LDrawLoader les fondrait dans le modèle au lieu d'en faire des objets.
    library = _library(tmp_path)
    (tmp_path / "parts/756.dat").write_text("0 ~Segment\n0 !LDRAW_ORG Subpart UPDATE 2013-01\n")
    line = "1 16 0 0 0 1 0 0 0 1 0 0 0 1"
    text = pack(f"0 x\n{line} 756.dat\n{line} 3001.dat\n", library, tmp_path).text
    assert "0 FILE 756.dat\n0 !LDRAW_ORG Unofficial_Part\n" in text
    assert "0 FILE 3001.dat\n0 !LDRAW_ORG Part\n" in text
    assert "0 FILE parts/s/3001s01.dat\n0 !LDRAW_ORG Subpart\n" in text
