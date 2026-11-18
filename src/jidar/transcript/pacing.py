"""Rythme des ticks (conception 2.8)."""

from collections.abc import Sequence
from typing import Protocol

#: Durée d'un tick de silence (spec I.3), en secondes.
SILENCE_TICK_DURATION = 0.1

#: Durée par défaut d'un tick de locution, celle de `UniformPacing`
#: (spec I.3), en secondes.
DEFAULT_LOCUTION_TICK_DURATION = 0.1


def silence_ticks(boundary: int) -> int:
    """Le nombre de ticks de silence avant la frontière `boundary` d'un
    silence : son tick d'ouverture, sans durée, n'en est pas un (spec I.3,
    conception 2.1)."""
    return max(boundary - 1, 0)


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
    """La politique par défaut : la même durée pour chaque tick."""

    def __init__(self, duration: float = DEFAULT_LOCUTION_TICK_DURATION):
        self._duration = duration

    def tick_duration(self, tick_index: int, ticks: Sequence[str]) -> float:
        return self._duration

