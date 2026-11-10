"""Modèle du transcript (conception 2) : données (`entities`), cœur des
opérations (`core`) et couche moteur (`engine`) ; re-exporte l'API
publique.
"""

from .core import TranscriptCore
from .engine import Transcript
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
]
