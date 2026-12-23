from pathlib import Path

import pytest

from brick_factory.errors import NotFoundError
from brick_factory.parts.colors import palette, resolve_color


@pytest.mark.parametrize(
    ("query", "code"),
    [
        ("rouge", 4),
        ("Rouge", 4),
        ("red", 4),
        (4, 4),
        ("4", 4),
        ("verte", 2),
        ("blanche", 15),
        ("noires", 0),
        ("gris foncé", 72),
        ("grise", 71),
        ("bleu fonce", 272),
        ("Light_Bluish_Grey", 71),
    ],
)
def test_resolve(query: str | int, code: int) -> None:
    assert resolve_color(query).code == code


def test_unknown_color_suggests() -> None:
    with pytest.raises(NotFoundError, match="rouge"):
        resolve_color("rougge")
    with pytest.raises(NotFoundError):
        resolve_color(99999)


def test_ldconfig_completes_the_table(tmp_path: Path) -> None:
    (tmp_path / "LDConfig.ldr").write_text(
        "0 !COLOUR Red   CODE   4   VALUE #000000   EDGE #333333\n"
        "0 !COLOUR Main_Colour CODE 16 VALUE #FFFF80 EDGE #333333\n"
        "0 !COLOUR Trans_Red CODE 36 VALUE #C91A09 EDGE #880000 ALPHA 128\n"
    )
    colors = palette(tmp_path)
    assert colors[4].name == "rouge"
    assert colors[36].alpha == 128
    assert 16 not in colors
    assert resolve_color("trans red", tmp_path).code == 36


def test_lowercase_ldconfig_is_found(tmp_path: Path) -> None:
    """La bibliothèque LDraw officielle le nomme en minuscules depuis 2026."""
    (tmp_path / "ldconfig.ldr").write_text("0 !COLOUR Essai CODE 9999 VALUE #123456 EDGE #000000\n")
    assert palette(tmp_path)[9999].value == "#123456"


def test_usual_ldraw_colors_have_french_names(tmp_path: Path) -> None:
    (tmp_path / "LDConfig.ldr").write_text(
        "0 !COLOUR Light_Grey CODE 7 VALUE #8A928D EDGE #333333\n"
        "0 !COLOUR Rare_Shade CODE 999 VALUE #8A928D EDGE #333333\n"
    )
    colors = palette(tmp_path)
    assert (colors[7].name, colors[999].name) == ("gris clair ancien", "Rare Shade")
    assert resolve_color("Light_Grey", tmp_path).code == 7
