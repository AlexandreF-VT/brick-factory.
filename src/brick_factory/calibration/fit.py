"""Du ressenti au réglage : quel décalage donne un emboîtement parfait ?

Chaque éprouvette d'une série a un décalage connu et une note, de −2 (trop lâche) à +2 (trop
serré). Un décalage plus grand serre toujours plus : on ajuste donc une courbe qui ne
redescend jamais (régression isotone), et le réglage est l'endroit où elle passe par zéro.
Une éprouvette mal imprimée ou mal notée, seule contre toutes les autres, est écartée ; elle est
signalée, comme celles qui se contredisent.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum

MIN_POINTS = 3
DOUBT = 1.0
"""Écart entre une note et la courbe à partir duquel l'éprouvette est à revérifier."""


class Verdict(StrEnum):
    MISSING = "missing"
    """Pas assez de notes."""
    FOUND = "found"
    TOO_LOOSE = "too_loose"
    """Tout est trop lâche : le bon réglage est plus serré que toute la série."""
    TOO_TIGHT = "too_tight"


@dataclass(frozen=True, slots=True)
class Fit:
    verdict: Verdict
    offset: float | None = None
    """Meilleur décalage (mm). Hors de la série : la valeur du bord, d'où repartir."""
    doubtful: list[int] = field(default_factory=list)
    """Rangs des notes qui contredisent les autres."""


def isotonic(values: Sequence[float]) -> list[float]:
    """Suite croissante la plus proche de ``values`` (moindres carrés).

    >>> isotonic([-2, 0, -1, 2])
    [-2.0, -0.5, -0.5, 2.0]
    """
    blocks: list[tuple[float, int]] = []
    for value in values:
        mean, size = float(value), 1
        while blocks and blocks[-1][0] > mean:
            before, count = blocks.pop()
            mean = (before * count + mean * size) / (count + size)
            size += count
        blocks.append((mean, size))
    return [mean for mean, size in blocks for _ in range(size)]


def _misfit(values: Sequence[float]) -> float:
    return sum((a - b) ** 2 for a, b in zip(values, isotonic(values), strict=True))


def _odd_one_out(values: Sequence[float]) -> int | None:
    """Rang de la note qui, à elle seule, explique presque tout le désaccord."""
    total = _misfit(values)
    if len(values) <= MIN_POINTS + 1 or total < DOUBT:
        return None
    left = [_misfit([*values[:i], *values[i + 1 :]]) for i in range(len(values))]
    best = min(left)
    # À égalité, rien ne dit laquelle est fausse : on garde les deux.
    return left.index(best) if best <= total / 4 and left.count(best) == 1 else None


def fit(points: Sequence[tuple[float, float]]) -> Fit:
    """``points`` : (décalage, note), dans n'importe quel ordre."""
    if len(points) < MIN_POINTS:
        return Fit(Verdict.MISSING)
    order = sorted(range(len(points)), key=lambda i: points[i][0])
    odd = _odd_one_out([points[i][1] for i in order])
    dropped = [] if odd is None else [order.pop(odd)]
    xs = [points[i][0] for i in order]
    curve = isotonic([points[i][1] for i in order])
    doubtful = sorted(
        dropped
        + [i for i, level in zip(order, curve, strict=True) if abs(points[i][1] - level) >= DOUBT]
    )
    if curve[-1] < 0:
        return Fit(Verdict.TOO_LOOSE, xs[-1], doubtful)
    if curve[0] > 0:
        return Fit(Verdict.TOO_TIGHT, xs[0], doubtful)
    # La courbe vaut zéro sur [début, fin] : on prend le milieu, le plus loin des deux défauts.
    first = next(i for i, level in enumerate(curve) if level >= 0)
    last = max(i for i, level in enumerate(curve) if level <= 0)
    start = _crossing(xs, curve, first - 1) if curve[first] > 0 else xs[first]
    end = _crossing(xs, curve, last) if curve[last] < 0 else xs[last]
    return Fit(Verdict.FOUND, round((start + end) / 2, 3), doubtful)


def _crossing(xs: Sequence[float], curve: Sequence[float], i: int) -> float:
    """Passage par zéro entre les rangs ``i`` et ``i + 1``."""
    low, high = curve[i], curve[i + 1]
    return xs[i] + (xs[i + 1] - xs[i]) * -low / (high - low)


def shrink_percent(
    lengths: Sequence[tuple[float, float]], compensated_percent: float
) -> float | None:
    """Retrait réel (%), d'après des couples (cote voulue, cote mesurée) en mm.

    ``compensated_percent`` : retrait déjà compensé dans les pièces mesurées.
    """
    wanted, measured = sum(a for a, _ in lengths), sum(b for _, b in lengths)
    if not wanted:
        return None
    kept = measured / wanted * (1 - compensated_percent / 100)
    return round((1 - kept) * 100, 3)
