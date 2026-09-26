from jidar.transcript.pacing import (
    SILENCE_TICK_DURATION,
    UniformPacing,
    elapsed_seconds,
    silence_ticks,
)


def test_silence_tick_duration_is_a_parameter():
    assert SILENCE_TICK_DURATION == 0.1


def test_silence_ticks():
    assert silence_ticks(0.5) == 5
    assert silence_ticks(0.1) == 1
    assert silence_ticks(0.13) == 1
    assert silence_ticks(1.0) == 10


def test_uniform_pacing_default():
    pacing = UniformPacing()
    assert pacing.tick_duration("a", 0) == 0.1
    assert pacing.tick_duration("ons", 123) == 0.1


def test_uniform_pacing_is_configurable():
    pacing = UniformPacing(duration=0.2)
    assert elapsed_seconds(["a", "b", "c"], pacing) == 0.6


def test_pacing_policy_can_depend_on_tick_content():
    # une politique qui fonde la durée sur le contenu (ici la longueur du
    # tick) — inpossible avec un index seul
    class ContentPacing:
        def tick_duration(self, tick: str, tick_index: int) -> float:
            return 0.2 if len(tick) > 3 else 0.1

    ticks = ["J", "'aime", " l", "es", " ch", "at", "ons"]
    assert elapsed_seconds(ticks, ContentPacing()) == 0.8


def test_locution_elapsed_time_derived_from_ticks():
    # 7 ticks de locution au pacing uniforme par défaut : 0,7 s, sans horloge réelle.
    ticks = ["J", "'aime", " l", "es", " ch", "at", "ons"]
    assert elapsed_seconds(ticks, UniformPacing()) == 0.7
