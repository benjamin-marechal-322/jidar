from collections.abc import Sequence
from typing import Protocol

# Durée d'un tick de silence (paramètre du système, spec I.3) : 0,1 s par défaut.
SILENCE_TICK_DURATION = 0.1


class PacingPolicy(Protocol):
    """Politique de pacing des ticks de locution : durée d'un tick donné.

    La politique reçoit le **texte** du tick et son index dans la locution :
    une politique syllabique peut donc fonder la durée sur le contenu
    (poids, syllabes, ponctuation), pas seulement sur la position.

    Le silence ne passe pas par la politique : ses ticks ont une durée égale,
    paramètre du système (SILENCE_TICK_DURATION, spec I.3).
    """

    def tick_duration(self, tick: str, tick_index: int) -> float: ...


class UniformPacing:
    def __init__(self, duration: float = SILENCE_TICK_DURATION):
        self._duration = duration

    def tick_duration(self, tick: str, tick_index: int) -> float:
        return self._duration


def silence_ticks(duration_s: float) -> int:
    """Nombre de ticks pour une durée de silence (ex. 0,5 s -> 5 ticks)."""
    return round(duration_s / SILENCE_TICK_DURATION)


def elapsed_seconds(ticks: Sequence[str], policy: PacingPolicy) -> float:
    """Durée totale des ticks de la locution donnés, selon la politique.

    Le temps est entièrement dérivé des ticks : aucune horloge réelle.
    """
    return round(sum(policy.tick_duration(tick, i) for i, tick in enumerate(ticks)), 9)
