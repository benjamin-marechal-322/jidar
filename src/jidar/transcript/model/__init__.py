"""Modèle du transcript (conception 2) : données (`entities`), cœur des
opérations (`core`) et transcript du moteur (`transcript`) ; re-exporte
l'API publique.
"""

from .core import TranscriptCore, event_prefix, is_word_boundary
from .entities import (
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
)
from .transcript import Transcript

__all__ = [
    "Annotation",
    "AnnotationType",
    "Document",
    "Event",
    "EndCause",
    "EventEnd",
    "EventType",
    "GameState",
    "INITIAL_STATE",
    "Marker",
    "Participant",
    "ParticipantRole",
    "Transcript",
    "TranscriptCore",
    "event_prefix",
    "is_word_boundary",
]
