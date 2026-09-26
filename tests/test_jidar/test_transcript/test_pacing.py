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
    assert pacing.tick_duration(0) == 0.1
    assert pacing.tick_duration(123) == 0.1


def test_uniform_pacing_is_configurable():
    pacing = UniformPacing(duration=0.2)
    assert elapsed_seconds(3, pacing) == 0.6


def test_pacing_policy_is_pluggable():
    class SyllablePacing:
        def tick_duration(self, tick_index: int) -> float:
            return 0.05 if tick_index % 2 == 0 else 0.15

    assert elapsed_seconds(4, SyllablePacing()) == 0.4


def test_locution_elapsed_time_derived_from_ticks():
    # 7 ticks de locution au pacing uniforme par défaut : 0,7 s, sans horloge réelle.
    assert elapsed_seconds(7, UniformPacing()) == 0.7
