from collections.abc import Sequence

from jidar.transcript.pacing import (
    DEFAULT_LOCUTION_TICK_DURATION,
    SILENCE_TICK_DURATION,
    PacingPolicy,
    UniformPacing,
)


def elapsed_seconds(ticks: Sequence[str], policy: PacingPolicy) -> float:
    """Durée totale des ticks d'une locution selon la politique."""
    return round(sum(policy.tick_duration(i, ticks) for i in range(len(ticks))), 9)


def test_silence_tick_duration_is_a_parameter():
    assert SILENCE_TICK_DURATION == 0.1


def test_uniform_pacing_default():
    assert DEFAULT_LOCUTION_TICK_DURATION == 0.1
    pacing = UniformPacing()
    assert pacing.tick_duration(0, ["a", "b"]) == 0.1
    assert pacing.tick_duration(1, ["a", "b"]) == 0.1


def test_uniform_pacing_is_configurable():
    pacing = UniformPacing(duration=0.2)
    assert elapsed_seconds(["a", "b", "c"], pacing) == 0.6


def test_pacing_policy_can_depend_on_tick_content():
    # une politique qui fonde la durée sur le contenu du tick (ici sa
    # longueur) — le texte se dérive de la liste : ticks[tick_index].
    class ContentPacing:
        def tick_duration(self, tick_index: int, ticks: Sequence[str]) -> float:
            return 0.2 if len(ticks[tick_index]) > 3 else 0.1

    ticks = ["J", "'aime", " l", "es", " ch", "at", "ons"]
    assert elapsed_seconds(ticks, ContentPacing()) == 0.8


def test_pacing_policy_can_depend_on_local_context():
    # la politique reçoit l'ensemble des ticks de la locution : elle peut
    # allonger le tick final (fin de phrase) — le contexte local de l'événement
    # est disponible, pas un index isolé (conception 2.8).
    class LastTickPacing:
        def tick_duration(self, tick_index: int, ticks: Sequence[str]) -> float:
            return 0.3 if tick_index == len(ticks) - 1 else 0.1

    ticks = ["J", "'aime", " l", "es", " ch", "at", "ons"]
    assert elapsed_seconds(ticks, LastTickPacing()) == 0.9


def test_locution_elapsed_time_derived_from_ticks():
    # 7 ticks de locution au pacing uniforme par défaut : 0,7 s, sans horloge réelle.
    ticks = ["J", "'aime", " l", "es", " ch", "at", "ons"]
    assert elapsed_seconds(ticks, UniformPacing()) == 0.7
