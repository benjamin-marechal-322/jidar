from typing import Protocol

# Durée d'un tick de silence (paramètre du système, spec I.3) : 0,1 s par défaut.
SILENCE_TICK_DURATION = 0.1


class PacingPolicy(Protocol):
    """Politique de pacing : durée d'un tick donné.

    Le silence utilise un tick de durée égale (paramètre SILENCE_TICK_DURATION).
    La locution utilise une politique pluggable (défaut : uniforme), pour pouvoir
    tester d'autres rythmes (ex. durée par syllabe) sans toucher au modèle.
    """

    def tick_duration(self, tick_index: int) -> float: ...


class UniformPacing:
    def __init__(self, duration: float = SILENCE_TICK_DURATION):
        self._duration = duration

    def tick_duration(self, tick_index: int) -> float:
        return self._duration


def silence_ticks(duration_s: float) -> int:
    """Nombre de ticks pour une durée de silence (ex. 0,5 s -> 5 ticks)."""
    return round(duration_s / SILENCE_TICK_DURATION)


def elapsed_seconds(ticks_count: int, policy: PacingPolicy) -> float:
    return round(sum(policy.tick_duration(i) for i in range(ticks_count)), 9)
