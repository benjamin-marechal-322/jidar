"""Modèle du transcript (conception 2) : données (`entities`), cœur des
opérations (`core`) et couche moteur (`engine`) ; re-exporte l'API
publique.
"""

from .core import TranscriptCore
from .engine import Transcript
from .entities import (
    INITIAL_STATE,
    REVEAL_EVENT_AND_PARTICIPANTS,
    REVEAL_EVENT_ONLY,
    REVEAL_NONE,
    Annotation,
    AnnotationType,
    Document,
    Event,
    EventType,
    GameState,
    Marker,
    Participant,
    ParticipantRole,
)

__all__ = [
    "Annotation",
    "AnnotationType",
    "Document",
    "Event",
    "EventType",
    "GameState",
    "INITIAL_STATE",
    "Marker",
    "Participant",
    "ParticipantRole",
    "REVEAL_EVENT_AND_PARTICIPANTS",
    "REVEAL_EVENT_ONLY",
    "REVEAL_NONE",
    "Transcript",
    "TranscriptCore",
]
