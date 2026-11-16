"""Le transcript (conception 2) : modèle de données, découpage en ticks,
normalisation, rythme et présentation ; re-exporte l'API publique."""

from .cut_points import CutPoint, Family, cut_points, ticks
from .model import (
    INITIAL_STATE,
    Annotation,
    AnnotationType,
    Document,
    EndCause,
    Event,
    EventEnd,
    EventType,
    GameState,
    Marker,
    Participant,
    ParticipantRole,
    Transcript,
    TranscriptCore,
    event_prefix,
)
from .normalization import (
    DEFAULT_SYMBOL_MAP,
    FakeNumberConverter,
    NumberConverter,
    normalize,
    normalize_chunk,
)
from .pacing import (
    DEFAULT_LOCUTION_TICK_DURATION,
    SILENCE_TICK_DURATION,
    PacingPolicy,
    UniformPacing,
)
from .presentation import (
    TextFormat,
    display_name,
    render_annotation,
    render_event,
    render_view,
)
from .vowel_sounds import word_vowel_sound_onsets

__all__ = [
    "Annotation",
    "AnnotationType",
    "DEFAULT_LOCUTION_TICK_DURATION",
    "DEFAULT_SYMBOL_MAP",
    "CutPoint",
    "Document",
    "Event",
    "EndCause",
    "EventEnd",
    "EventType",
    "Family",
    "FakeNumberConverter",
    "GameState",
    "INITIAL_STATE",
    "Marker",
    "NumberConverter",
    "PacingPolicy",
    "Participant",
    "ParticipantRole",
    "SILENCE_TICK_DURATION",
    "TextFormat",
    "Transcript",
    "TranscriptCore",
    "UniformPacing",
    "cut_points",
    "display_name",
    "event_prefix",
    "normalize",
    "normalize_chunk",
    "render_annotation",
    "render_event",
    "render_view",
    "ticks",
    "word_vowel_sound_onsets",
]
