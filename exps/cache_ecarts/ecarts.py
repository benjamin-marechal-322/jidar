"""Mesure des écarts entre deux calculs des mêmes log-probabilités (fonctions
pures, sans serveur). Un calcul (une variante de `mesure.py`) donne, pour
chaque position mesurée (`positions`), la log-probabilité du token qui suit
dans le texte (`actual`) et les meilleures (`top`, token -> log-probabilité),
puis la distribution du token qui suit le texte entier (`next`)."""

import math
import statistics


def total_variation(a: dict[str, float], b: dict[str, float]) -> float:
    """Distance en variation totale entre deux distributions tronquées à leurs
    meilleurs tokens (log-probabilités) ; un token absent d'un côté y compte
    pour zéro. La masse hors des listes est ignorée : c'est une approximation,
    exacte quand les listes couvrent presque toute la masse."""
    tokens = a.keys() | b.keys()
    return 0.5 * sum(abs(math.exp(a.get(t, -math.inf)) - math.exp(b.get(t, -math.inf)))
                     for t in tokens)


def argmax(distribution: dict[str, float]) -> str:
    return max(distribution, key=distribution.get)


def compare(reference: dict, other: dict) -> dict:
    """Écarts de `other` à `reference` sur la région mesurée et sur la
    distribution finale.

    - `delta_mean` et `delta_se` : moyenne signée (autre - référence) des
      log-probabilités du token effectif, et son erreur type. Un bruit de
      calcul donne une moyenne nulle aux erreurs près ; une moyenne nettement
      négative veut dire que l'autre calcul prédit moins bien le texte réel :
      le signe d'un calcul faux plutôt que bruité.
    - `abs_mean`, `abs_p95`, `abs_max` : ampleur des écarts.
    - `tv_mean`, `tv_max` : variation totale entre distributions, position par
      position ; `flips` : positions où le token le plus probable change,
      sur `n_top` positions comparables.
    - `next_tv` : variation totale sur la distribution finale (la décision,
      pour un prompt de jidar).

    Les positions sans valeur (`None`, d'un côté ou de l'autre) sont
    ignorées ; sans aucune position comparable, les écarts valent `nan`."""
    deltas = [o - r for r, o in zip(reference["actual"], other["actual"])
              if r is not None and o is not None]
    tops = [(r, o) for r, o in zip(reference["top"], other["top"]) if r and o]
    tvs = [total_variation(r, o) for r, o in tops]
    flips = sum(argmax(r) != argmax(o) for r, o in tops)
    magnitudes = sorted(abs(d) for d in deltas)
    nan = math.nan
    spread = statistics.stdev(deltas) / math.sqrt(len(deltas)) if len(deltas) > 1 else 0.0
    return {
        "n": len(deltas),
        "delta_mean": statistics.fmean(deltas) if deltas else nan,
        "delta_se": spread,
        "abs_mean": statistics.fmean(magnitudes) if deltas else nan,
        "abs_p95": magnitudes[min(len(magnitudes) - 1, int(0.95 * len(magnitudes)))]
        if deltas else nan,
        "abs_max": magnitudes[-1] if deltas else nan,
        "tv_mean": statistics.fmean(tvs) if tvs else nan,
        "tv_max": max(tvs) if tvs else nan,
        "flips": flips,
        "n_top": len(tops),
        "next_tv": total_variation(reference["next"], other["next"]),
    }


def by_distance(reference: dict, other: dict, split: int,
                bounds: tuple[int, ...]) -> list[tuple[str, int, float]]:
    """Écart absolu moyen selon la distance de la position mesurée
    (`reference["positions"]`) à la coupure du cache (`split`) : un défaut lié
    à la fenêtre glissante se verrait tant que la fenêtre recouvre la coupure.
    Rend (tranche, nombre, écart moyen)."""
    edges = (0, *bounds, math.inf)
    triples = list(zip(reference["positions"], reference["actual"], other["actual"]))
    rows = []
    for low, high in zip(edges, edges[1:]):
        values = [abs(o - r) for p, r, o in triples
                  if r is not None and o is not None and low <= p - split < high]
        if values:
            label = f"{low}-{high}" if high != math.inf else f"{low}+"
            rows.append((label, len(values), statistics.fmean(values)))
    return rows


HEADER = (f"{'variante':24} {'cache':>11} {'Δ moyen':>15} {'|Δ| moy':>8} {'p95':>7} "
          f"{'max':>7} {'VT moy':>7} {'VT max':>7} {'bascules':>8} {'VT fin':>7}")


def row(label: str, cached: str, m: dict) -> str:
    delta = f"{m['delta_mean']:+.4f}±{m['delta_se']:.4f}"
    return (f"{label:24} {cached:>11} {delta:>15} {m['abs_mean']:8.4f} {m['abs_p95']:7.4f} "
            f"{m['abs_max']:7.3f} {m['tv_mean']:7.4f} {m['tv_max']:7.3f} "
            f"{m['flips']:>4}/{m['n_top']:<3} {m['next_tv']:7.4f}")


def top_next(distribution: dict[str, float], decode, count: int = 5) -> str:
    """Les meilleurs tokens de la distribution finale, lisibles."""
    best = sorted(distribution.items(), key=lambda item: -item[1])[:count]
    return " ".join(f"{decode(token)!r}:{math.exp(lp):.3f}" for token, lp in best)
