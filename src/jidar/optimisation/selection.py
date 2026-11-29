"""Le classement des candidats (conception 9) : la moyenne de chaque critère
sur les parties d'un candidat — les « non évaluable » ignorés —, celle de
chaque axe, puis des fronts de Pareto sur les axes : un candidat en domine
un autre s'il fait au moins aussi bien sur chaque axe et mieux sur l'un. Un
candidat n'est pas forcé de battre l'autre : deux candidats meilleurs chacun
sur un axe restent ensemble sur le front."""

from collections.abc import Iterable, Mapping, Sequence
from statistics import mean

from .criteres import AXES, CRITERIA


def criterion_means(verdicts: Iterable[Mapping[str, int | None]]) -> dict[str, float | None]:
    """La moyenne de chaque critère sur des parties ; None si aucune partie
    n'en a jugé."""
    rows = list(verdicts)
    out = {}
    for criterion in CRITERIA:
        values = [row[criterion.key] for row in rows if row.get(criterion.key) is not None]
        out[criterion.key] = mean(values) if values else None
    return out


def axis_scores(means: Mapping[str, float | None]) -> dict[str, float | None]:
    """La note de chaque axe : la moyenne de ses critères jugés."""
    out = {}
    for axis in AXES:
        values = [means[c.key] for c in CRITERIA if c.axis == axis and means[c.key] is not None]
        out[axis] = mean(values) if values else None
    return out


def dominates(a: Mapping[str, float | None], b: Mapping[str, float | None]) -> bool:
    """`a` domine-t-il `b` ? Un axe non jugé compte pour le minimum (1)."""
    va = [1.0 if a[axis] is None else a[axis] for axis in AXES]
    vb = [1.0 if b[axis] is None else b[axis] for axis in AXES]
    return all(x >= y for x, y in zip(va, vb)) and any(x > y for x, y in zip(va, vb))


def fronts(scores: Mapping[str, Mapping[str, float | None]]) -> list[list[str]]:
    """Les fronts de Pareto successifs : le premier, des candidats que nul ne
    domine ; le suivant, de ceux que seul le premier domine ; etc."""
    left = dict(scores)
    out = []
    while left:
        front = [name for name in left
                 if not any(dominates(left[other], left[name]) for other in left if other != name)]
        out.append(sorted(front))
        for name in front:
            del left[name]
    return out


def ranking(scores: Mapping[str, Mapping[str, float | None]],
            overall: Mapping[str, float | None]) -> list[str]:
    """Les candidats dans l'ordre : front par front, et dans un front par
    impression d'ensemble puis par moyenne des axes, décroissantes."""
    def key(name: str) -> tuple[float, float]:
        axes = [v for v in scores[name].values() if v is not None]
        return (-(overall.get(name) or 0.0), -(mean(axes) if axes else 0.0))
    return [name for front in fronts(scores) for name in sorted(front, key=key)]


def best(scores: Mapping[str, Mapping[str, float | None]], overall: Mapping[str, float | None],
         count: int) -> Sequence[str]:
    """Les `count` premiers du classement."""
    return ranking(scores, overall)[:count]
