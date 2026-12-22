"""Contrôle d'un modèle importé : ses pièces sont-elles celles de la boîte ?

LDraw et Rebrickable ne numérotent pas tout pareil. On rapproche donc les deux listes
par passes, de la plus stricte à la plus souple, à couleur égale :

1. même numéro ;
2. autre numéro de la même pièce (alias LDraw), puis variante de moule (3794a / 3794b,
   ou ancien moule selon Rebrickable) ;
3. même pièce avec un autre décor (visage, torse : les numéros de décor diffèrent) ;
4. ensembles : un torse Rebrickable contient bras et mains, un raccourci LDraw
   contient plusieurs pièces ;
5. tuyaux et câbles, dont LDraw décrit la forme et non le numéro.

Tout ce qui n'est pas « même numéro » est listé : le résultat dit ce qui a été
supposé. Ce qui reste est manquant, en trop, ou d'une autre couleur.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field

from brick_factory.project.model import BrickModel
from brick_factory.sources.ldraw_geometry import LDrawLibrary
from brick_factory.sources.ldraw_text import references

#: Couleurs Rebrickable « inconnue » et « sans couleur ».
ANY_COLOR = frozenset({-1, 9999})

ALIAS = "autre numéro"
MOLD = "variante de moule"
PRINT = "décor différent"
ASSEMBLY = "ensemble"
FLEXIBLE = "pièce souple"


@dataclass(frozen=True, slots=True)
class InventoryRow:
    part: str
    color_id: int
    quantity: int
    name: str
    color: str


class Difference(BaseModel):
    """Pièce manquante ou en trop."""

    part: str
    name: str
    color: str
    count: int


class Equivalence(BaseModel):
    """Rapprochement qui n'est pas un numéro identique."""

    official: str
    model: str
    reason: str
    count: int


class InventoryCheck(BaseModel):
    """Résultat du contrôle (``inventory.json`` d'une version importée)."""

    set_number: str = ""
    layout: Literal["model", "parts"] = "model"
    """``parts`` : planche de pièces non assemblées, faute de modèle 3D."""
    status: Literal["exact", "equivalent", "different"] = "exact"
    official: int = 0
    """Pièces de l'inventaire officiel, sans rechanges ni autocollants."""
    model: int = 0
    """Pièces du modèle LDraw (un torse de figurine y compte pour cinq)."""
    matched: int = 0
    """Pièces officielles retrouvées dans le modèle, dans la bonne couleur."""
    equivalents: list[Equivalence] = Field(default_factory=list)
    colors: list[Equivalence] = Field(default_factory=list)
    """Pièce présente, mais d'une autre couleur."""
    missing: list[Difference] = Field(default_factory=list)
    extra: list[Difference] = Field(default_factory=list)
    stickers: int = 0


#: « 3626cpr0001 » : base 3626, moule c, décor pr0001 ; « 122c01 » : base 122, ensemble c01.
_NUMBER = re.compile(r"(?P<base>u?\d+)(?P<mold>[a-z]??)(?P<print>p\w*?)?(?P<assembly>c\d+[a-z]?)?")
_FLEXIBLE_NAME = re.compile(r"\b(hose|tube|tubing|cable|string|rope|chain|rubber|band)\b", re.I)
#: Tuyau que d'anciens modèles dessinent morceau par morceau : bouts, puis segments.
_HOSE_END, _HOSE_SEGMENTS = "750", ("755", "756")
#: Gris d'avant et d'après 2004, souvent confondus : (Light, Light Bluish), (Dark, Dark Bluish).
_GREYS = {(7, 71), (71, 7), (8, 72), (72, 8)}
_SET_PREFIX = re.compile(r"^\S+ - ")


@dataclass(frozen=True, slots=True)
class Number:
    base: str
    assembly: str
    printed: str


def split_number(number: str) -> Number:
    """Sépare la base, l'ensemble et le décor d'un numéro Rebrickable ou LDraw."""
    match = _NUMBER.fullmatch(number)
    if match is None:
        return Number(number, "", "")
    return Number(match["base"], match["assembly"] or "", match["print"] or "")


def is_sticker(row: InventoryRow) -> bool:
    return "sticker" in row.name.lower()


def assembly(official: str) -> list[tuple[str, ...]]:
    """Pièces LDraw d'un ensemble Rebrickable, la principale d'abord ; vide sinon.

    Chaque pièce est donnée par ses numéros possibles.
    """
    if re.fullmatch(r"973.*c\d+\w*", official):  # torse, bras et mains montés
        hand = ("3820", "983")
        return [("973",), ("3818", "981"), ("3819", "982"), hand, hand]
    if re.fullmatch(r"970c.*", official):  # hanches et jambes montées
        return [("3815", "970"), ("3816", "971"), ("3817", "972")]
    if re.fullmatch(r"298c\d+", official):  # petit levier sur sa base
        return [("4592",), ("4593",)]
    return []


Key = tuple[str, int | None]
Same = Callable[[str, str], str | None]
"""(numéro officiel, numéro LDraw) → raison du rapprochement, ``None`` sinon."""


class _Matcher:
    def __init__(
        self,
        inventory: Iterable[InventoryRow],
        model: BrickModel,
        library: LDrawLibrary | None,
        colors: Mapping[int, int | None],
        alternates: Mapping[str, set[str]],
    ) -> None:
        self.library = library
        self.colors = colors
        self.alternates = alternates
        self.check = InventoryCheck(model=len(model.bricks))
        self.need: Counter[Key] = Counter()
        self.have: Counter[Key] = Counter()
        self.names: dict[str, str] = {}
        self.color_names: dict[int | None, str] = {}
        self.official_names: dict[str, str] = {}
        for row in inventory:
            if is_sticker(row):
                self.check.stickers += row.quantity
                continue
            self.need[row.part.lower(), row.color_id] += row.quantity
            self.official_names[row.part.lower()] = row.name
            self.color_names[row.color_id] = row.color
        self.check.official = self.need.total()
        self.flexible: set[str] = set()
        for brick in model.bricks:
            number = _SET_PREFIX.sub("", brick.ldraw_id)
            color = self._color(brick.color_code)
            self.have[number, color] += 1
            self.names.setdefault(number, brick.name)
            self.color_names.setdefault(color, brick.color_name)
            if brick.flexible:
                self.flexible.add(number)
        self._join_hoses()
        self.equivalents: Counter[tuple[str, str, str]] = Counter()

    def _color(self, code: int) -> int | None:
        """Numéro Rebrickable ; une couleur sans équivalent garde un numéro à part."""
        found = self.colors.get(code)
        return found if found is not None else -1000 - code

    def _join_hoses(self) -> None:
        """Compte un tuyau dessiné en segments comme une seule pièce souple."""
        for (number, color), count in list(self.have.items()):
            if number == _HOSE_END and count % 2 == 0:
                self.have[number, color] = count // 2
                self.flexible.add(number)
                for segment in _HOSE_SEGMENTS:
                    del self.have[segment, color]

    # --- Passes ------------------------------------------------------------

    def run(self) -> InventoryCheck:
        self._loose_passes()
        self._official_assemblies()
        self._open_shortcuts()
        self._loose_passes()
        self._official_assemblies()
        self._pair(self._is_hose)
        self._other_colors()
        return self._report()

    def _loose_passes(self) -> None:
        for same in (self._identical, self._alias, self._other_mold, self._other_print):
            self._pair(same)

    def _pair(self, same: Same) -> None:
        for official, wanted in sorted(self.need):
            for number, color in sorted(self.have, key=str):
                if color != wanted and wanted not in ANY_COLOR:
                    continue
                count = min(self.need[official, wanted], self.have[number, color])
                if count > 0 and (reason := same(official, number)) is not None:
                    self.need[official, wanted] -= count
                    self.have[number, color] -= count
                    self.check.matched += count
                    if reason:
                        self.equivalents[official, number, reason] += count

    @staticmethod
    def _identical(official: str, number: str) -> str | None:
        return "" if official == number else None

    def _alias(self, official: str, number: str) -> str | None:
        return ALIAS if self._current(official) == self._current(number) else None

    def _current(self, number: str) -> str:
        """Numéro que LDraw retient pour une pièce qui en a plusieurs (titre « =… »)."""
        name = f"{number}.dat"
        if self.library is None or not self.library.has(name):
            return number
        text = self.library.text(name)
        targets = references(text)
        alias = text.lstrip("\ufeff").removeprefix("0").lstrip().startswith("=")
        return targets[0].removesuffix(".dat") if alias and len(targets) == 1 else number

    def _other_mold(self, official: str, number: str) -> str | None:
        a, b = split_number(official), split_number(number)
        if (a.base, a.assembly, a.printed) == (b.base, b.assembly, b.printed):
            return MOLD
        others = map(split_number, self.alternates.get(official, ()))
        known = {(o.base, o.assembly, o.printed) for o in others}
        return MOLD if (b.base, b.assembly, b.printed) in known else None

    @staticmethod
    def _other_print(official: str, number: str) -> str | None:
        a, b = split_number(official), split_number(number)
        return PRINT if (a.base, a.assembly) == (b.base, b.assembly) else None

    def _is_hose(self, official: str, number: str) -> str | None:
        named = _FLEXIBLE_NAME.search(self.official_names[official])
        return FLEXIBLE if number in self.flexible and named else None

    # --- Ensembles ---------------------------------------------------------

    def _official_assemblies(self) -> None:
        """Pièce officielle présente en morceaux dans le modèle LDraw."""
        for official, color in sorted(self.need):
            components = self._components(official, color)
            while components and self.need[official, color] > 0:
                taken = self._take(components)
                if taken is None:
                    break
                self.need[official, color] -= 1
                self.check.matched += 1
                self.equivalents[official, " + ".join(taken), ASSEMBLY] += 1

    def _components(self, official: str, color: int | None) -> list[tuple[set[str], int | None]]:
        """Morceaux attendus : (numéros possibles, couleur ou ``None`` si libre)."""
        if known := assembly(official):
            # La couleur officielle est celle de la pièce principale, sauf pour les jambes.
            main = None if official.startswith("970") else color
            return [(set(numbers), None if i else main) for i, numbers in enumerate(known)]
        return [({number}, shade) for number, shade in self._shortcut(official, color)]

    def _shortcut(self, number: str, color: int | None) -> list[Key]:
        """Contenu d'un raccourci LDraw (fichier fait de plusieurs pièces)."""
        name = f"{number}.dat"
        if self.library is None or not self.library.has(name):
            return []
        text = self.library.text(name)
        if "!LDRAW_ORG Shortcut" not in text:
            return []
        found: list[Key] = []
        for line in text.splitlines():
            fields = line.split(maxsplit=14)
            if len(fields) == 15 and fields[0] == "1":
                part = fields[14].strip().lower().removesuffix(".dat")
                shade = color if not fields[1].isdigit() or fields[1] == "16" else None
                shade = self._color(int(fields[1])) if shade is None else shade
                found.append((part, shade))
                self.names.setdefault(part, self.library.title(part) or part)
        return found if len(found) > 1 else []

    def _take(self, components: list[tuple[set[str], int | None]]) -> list[str] | None:
        """Retire du modèle un exemplaire de chaque morceau, ou rien s'il en manque un."""
        left = self.have.copy()
        taken = []
        for numbers, color in components:
            found = next(
                (
                    key
                    for key, count in sorted(left.items(), key=str)
                    if count > 0
                    and (color is None or key[1] == color)
                    and (key[0] in numbers or split_number(key[0]).base in numbers)
                ),
                None,
            )
            if found is None:
                return None
            left[found] -= 1
            taken.append(found[0])
        self.have = left
        return taken

    def _open_shortcuts(self) -> None:
        """Raccourci du modèle que l'inventaire donne en pièces détachées."""
        wanted: set[str] = set()
        for (part, color), count in self.need.items():
            if count > 0:
                wanted.add(split_number(part).base)
                wanted.update(*(numbers for numbers, _ in self._components(part, color)))
        for (number, color), count in list(self.have.items()):
            parts = self._shortcut(number, color) if count > 0 else []
            if any(split_number(part).base in wanted for part, _ in parts):
                del self.have[number, color]
                for key in parts:
                    self.have[key] += count

    # --- Résultat ----------------------------------------------------------

    def _other_colors(self) -> None:
        found: Counter[tuple[str, str, str]] = Counter()
        passes = [
            (same, greys)
            for greys in (True, False)
            for same in (self._identical, self._alias, self._other_mold)
        ]
        for same, greys in passes:
            for (official, wanted), need in sorted(self.need.items()):
                for (number, color), have in sorted(self.have.items(), key=str):
                    count = min(need, have)
                    if greys and (wanted, color) not in _GREYS:
                        continue
                    if count <= 0 or same(official, number) is None:
                        continue
                    need -= count
                    self.need[official, wanted] -= count
                    self.have[number, color] -= count
                    a = f"{official}, {self.color_names.get(wanted, wanted)}"
                    b = f"{number}, {self.color_names.get(color, color)}"
                    found[a, b, "autre couleur"] += count
        self.check.colors = _equivalences(found)

    def _report(self) -> InventoryCheck:
        check = self.check
        check.equivalents = _equivalences(self.equivalents)
        check.missing = self._differences(self.need, self.official_names)
        check.extra = self._differences(self.have, self.names)
        if check.missing or check.extra or check.colors:
            check.status = "different"
        elif check.equivalents:
            check.status = "equivalent"
        return check

    def _differences(self, counts: Counter[Key], names: dict[str, str]) -> list[Difference]:
        return [
            Difference(
                part=part,
                name=names.get(part, part),
                color=self.color_names.get(color, str(color)),
                count=count,
            )
            for (part, color), count in sorted(counts.items(), key=str)
            if count > 0
        ]


def _equivalences(found: Counter[tuple[str, str, str]]) -> list[Equivalence]:
    return [
        Equivalence(official=a, model=b, reason=reason, count=count)
        for (a, b, reason), count in sorted(found.items())
    ]


def compare(
    inventory: Iterable[InventoryRow],
    model: BrickModel,
    library: LDrawLibrary | None,
    colors: Mapping[int, int | None],
    alternates: Mapping[str, set[str]] | None = None,
) -> InventoryCheck:
    """Compare l'inventaire officiel aux pièces du modèle.

    ``colors`` : code LDraw → numéro Rebrickable ; ``alternates`` : numéro officiel →
    autres numéros de la même pièce.
    """
    return _Matcher(inventory, model, library, colors, alternates or {}).run()
