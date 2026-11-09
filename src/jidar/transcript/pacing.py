"""Rythme des ticks (conception 2.8)."""

from collections.abc import Sequence
from typing import Protocol

# Durée d'un tick de silence (paramètre du système, spec I.3) : 0,1 s par défaut.
SILENCE_TICK_DURATION = 0.1


class PacingPolicy(Protocol):
    """Politique de rythme : la durée d'un tick de locution (spec I.3).

    Elle reçoit l'index du tick et la liste des ticks de sa locution (le
    texte du tick est `ticks[tick_index]`) : elle peut se fonder sur le
    contenu et la position (syllabe, ponctuation, fin de phrase), jamais sur
    les événements voisins. Le silence n'y passe pas : ses ticks durent
    `SILENCE_TICK_DURATION`.
    """

    def tick_duration(self, tick_index: int, ticks: Sequence[str]) -> float: ...


class UniformPacing:
    def __init__(self, duration: float = SILENCE_TICK_DURATION):
        self._duration = duration

    def tick_duration(self, tick_index: int, ticks: Sequence[str]) -> float:
        return self._duration


def silence_ticks(duration_s: float) -> int:
    """Nombre de ticks pour une durée de silence (ex. 0,5 s -> 5 ticks)."""
    return round(duration_s / SILENCE_TICK_DURATION)


def elapsed_seconds(ticks: Sequence[str], policy: PacingPolicy) -> float:
    """Durée totale des ticks d'une locution selon la politique : le temps est
    dérivé des ticks, sans horloge."""
    return round(sum(policy.tick_duration(i, ticks) for i in range(len(ticks))), 9)
