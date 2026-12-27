"""Couleurs LDraw : code, nom français, valeur affichée.

La table intégrée couvre les teintes courantes (noms français pour parler à
Claude). Quand la bibliothèque LDraw est installée, son ``LDConfig.ldr`` ajoute
toutes les autres couleurs, par code ou par nom anglais.
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from brick_factory.errors import NotFoundError


@dataclass(frozen=True, slots=True)
class Color:
    code: int
    name: str
    """Nom affiché (français pour la table intégrée)."""
    ldraw_name: str
    value: str
    edge: str = "#333333"
    alpha: int = 255

    @property
    def rgb(self) -> tuple[int, int, int]:
        text = self.value.lstrip("#")
        return int(text[:2], 16), int(text[2:4], 16), int(text[4:6], 16)

    @property
    def ldraw_line(self) -> str:
        """Définition au format LDraw (méta-commande ``!COLOUR``)."""
        line = f"0 !COLOUR {self.ldraw_name} CODE {self.code} VALUE {self.value} EDGE {self.edge}"
        return line if self.alpha == 255 else f"{line} ALPHA {self.alpha}"


_BUILTIN = (
    Color(0, "noir", "Black", "#1B2A34", "#808080"),
    Color(1, "bleu", "Blue", "#1E5AA8"),
    Color(2, "vert", "Green", "#00852B"),
    Color(3, "turquoise foncé", "Dark_Turquoise", "#069D9F"),
    Color(4, "rouge", "Red", "#B40000"),
    Color(5, "rose foncé", "Dark_Pink", "#D3359D"),
    Color(10, "vert clair", "Bright_Green", "#58AB41"),
    Color(13, "rose", "Pink", "#F6A9BB"),
    Color(14, "jaune", "Yellow", "#FAC80A"),
    Color(15, "blanc", "White", "#F4F4F4"),
    Color(19, "beige", "Tan", "#B0A06F"),
    Color(22, "violet", "Purple", "#671F81"),
    Color(25, "orange", "Orange", "#D67923"),
    Color(26, "magenta", "Magenta", "#901F76"),
    Color(27, "vert citron", "Lime", "#A5CA18"),
    Color(28, "beige foncé", "Dark_Tan", "#897D62"),
    Color(70, "marron", "Reddish_Brown", "#5F3109", "#808080"),
    Color(71, "gris clair", "Light_Bluish_Grey", "#969696"),
    Color(72, "gris foncé", "Dark_Bluish_Grey", "#646464"),
    Color(73, "bleu moyen", "Medium_Blue", "#7396C8"),
    Color(212, "bleu clair", "Bright_Light_Blue", "#9DC3F7"),
    Color(272, "bleu foncé", "Dark_Blue", "#19325A"),
    Color(288, "vert foncé", "Dark_Green", "#00451A"),
    Color(320, "rouge foncé", "Dark_Red", "#720012"),
    Color(47, "transparent", "Trans_Clear", "#FCFCFC", "#C3C3C3", 128),
)
#: Noms français des autres couleurs fréquentes dans les sets, par nom LDraw.
_FRENCH = {
    "Light_Grey": "gris clair ancien",
    "Dark_Grey": "gris foncé ancien",
    "Brown": "marron ancien",
    "Rubber_Black": "noir caoutchouc",
    "Trans_Dark_Blue": "bleu foncé transparent",
    "Trans_Light_Blue": "bleu clair transparent",
    "Trans_Medium_Blue": "bleu moyen transparent",
    "Trans_Red": "rouge transparent",
    "Trans_Green": "vert transparent",
    "Trans_Neon_Green": "vert fluo transparent",
    "Trans_Yellow": "jaune transparent",
    "Trans_Orange": "orange transparent",
    "Trans_Neon_Orange": "orange fluo transparent",
    "Trans_Brown": "fumé transparent",
    "Trans_Black": "noir transparent",
    "Bright_Light_Orange": "orange clair",
    "Bright_Light_Yellow": "jaune clair",
    "Dark_Orange": "orange foncé",
    "Dark_Brown": "brun foncé",
    "Dark_Purple": "violet foncé",
    "Medium_Lavender": "lavande moyen",
    "Lavender": "lavande",
    "Dark_Azure": "azur foncé",
    "Medium_Azure": "azur moyen",
    "Olive_Green": "vert olive",
    "Sand_Green": "vert sable",
    "Sand_Blue": "bleu sable",
    "Light_Nougat": "chair clair",
    "Medium_Nougat": "chair moyen",
    "Nougat": "chair",
    "Flat_Silver": "argent mat",
    "Metallic_Silver": "argent métallisé",
    "Metallic_Gold": "or métallisé",
    "Pearl_Gold": "or nacré",
    "Chrome_Silver": "argent chromé",
    "Chrome_Gold": "or chromé",
}
_ALIASES = {"gris": 71, "brun": 70, "lime": 27, "sable": 19}

_COLOUR_LINE = re.compile(
    r"^0\s+!COLOUR\s+(?P<name>\S+)\s+CODE\s+(?P<code>\d+)\s+VALUE\s+(?P<value>#[0-9A-Fa-f]{6})"
    r"\s+EDGE\s+(?P<edge>#[0-9A-Fa-f]{6})(?:.*\bALPHA\s+(?P<alpha>\d+))?"
)


def _key(text: str) -> str:
    """Minuscules, sans accents, séparateurs réduits à une espace."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[\s_\-]+", " ", plain).strip().lower()


def _color_file(ldraw_root: Path) -> Path | None:
    """``LDConfig.ldr``, écrit en minuscules dans certaines versions de la bibliothèque."""
    for name in ("LDConfig.ldr", "ldconfig.ldr"):
        if (ldraw_root / name).is_file():
            return ldraw_root / name
    return None


@lru_cache(maxsize=4)
def palette(ldraw_root: Path | None = None) -> dict[int, Color]:
    """Couleurs par code : table intégrée, complétée par ``LDConfig.ldr`` si présent."""
    colors = {c.code: c for c in _BUILTIN}
    config = _color_file(ldraw_root) if ldraw_root else None
    if config is not None:
        for line in config.read_text(encoding="utf-8", errors="replace").splitlines():
            match = _COLOUR_LINE.match(line.strip())
            if match is None or int(match["code"]) in (16, 24):  # couleurs « héritées »
                continue
            code = int(match["code"])
            colors.setdefault(
                code,
                Color(
                    code,
                    _FRENCH.get(match["name"], match["name"].replace("_", " ")),
                    match["name"],
                    match["value"],
                    match["edge"],
                    int(match["alpha"] or 255),
                ),
            )
    return colors


def resolve_color(query: str | int, ldraw_root: Path | None = None) -> Color:
    """Couleur à partir d'un nom français, d'un nom LDraw anglais ou d'un code."""
    colors = palette(ldraw_root)
    text = str(query).strip()
    if text.isdigit():
        if int(text) in colors:
            return colors[int(text)]
        raise NotFoundError(f"code couleur LDraw inconnu : {text}")
    names: dict[str, Color] = {}
    for color in colors.values():
        names.setdefault(_key(color.name), color)
        names.setdefault(_key(color.ldraw_name), color)
    for alias, code in _ALIASES.items():
        names.setdefault(alias, colors[code])
    key = _key(text)
    if key in names:
        return names[key]
    # Accords : « verte », « blanche », « grise », « noires »…
    feminine = {"blanche": "blanc", "violette": "violet", "grise": "gris"}
    singular = " ".join(feminine.get(w.rstrip("s"), w) for w in key.split())
    for candidate in (singular, singular.rstrip("s"), singular.rstrip("s").rstrip("e")):
        if candidate in names:
            return names[candidate]
    close = difflib.get_close_matches(key, names, n=3)
    hint = f" (proches : {', '.join(names[c].name for c in close)})" if close else ""
    raise NotFoundError(f"couleur inconnue : {text}{hint}")


def nearest_color(value: str) -> Color:
    """Couleur courante la plus proche d'une valeur ``#RRGGBB``."""

    def rgb(text: str) -> tuple[int, ...]:
        return tuple(int(text[i : i + 2], 16) for i in (1, 3, 5))

    target = rgb(value)
    solid = [c for c in _BUILTIN if c.alpha == 255]
    return min(
        solid, key=lambda c: sum((a - b) ** 2 for a, b in zip(rgb(c.value), target, strict=True))
    )
