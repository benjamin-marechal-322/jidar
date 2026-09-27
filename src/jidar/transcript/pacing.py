from collections.abc import Sequence
from typing import Protocol

# Durée d'un tick de silence (paramètre du système, spec I.3) : 0,1 s par défaut.
SILENCE_TICK_DURATION = 0.1


class PacingPolicy(Protocol):
    """Politique de pacing des ticks de locution : durée d'un tick donné.

    La politique reçoit l'**index du tick** dans la locution et la
    **liste complète des ticks** de la locution (A.16) : le contexte local de
    l'événement. Le texte du tick se dérive de la liste
    (`tick = ticks[tick_index]`) ; la politique peut reconstituer la locution
    complète (concaténation) et fonder la durée sur le contenu et la position
    (poids, syllabes, ponctuation, fin de phrase), pas sur un index isolé.

    Hypothèse d'isolation locale (A.16) : la durée d'un tick ne dépend que
    des informations de son propre événement, pas des événements voisins.

    Le silence ne passe pas par la politique : ses ticks ont une durée égale,
    paramètre du système (SILENCE_TICK_DURATION, spec I.3).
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
    """Durée totale des ticks de la locution donnés, selon la politique.

    Le temps est entièrement dérivé des ticks : aucune horloge réelle.
    """
    return round(sum(policy.tick_duration(i, ticks) for i in range(len(ticks))), 9)
