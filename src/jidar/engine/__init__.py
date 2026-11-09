"""Le moteur de conversation (conception 4) : une machine à états sans
entrées-sorties — il reçoit des événements et renvoie des ordres — et les
pilotes qui exécutent ces ordres."""

from .engine import Engine, EngineConfig
from .policies import (
    AnticipationPolicy,
    ArbitrationPolicy,
    LeadAnticipation,
    UniformArbitration,
)
from .signals import (
    ApplyToSpeculative,
    Ask,
    AskAnswered,
    Cancel,
    Command,
    Generate,
    Input,
    MessagesReceived,
    SegmentGenerated,
    SendToReactive,
    Wait,
    WaitElapsed,
)

__all__ = [
    "AnticipationPolicy",
    "ApplyToSpeculative",
    "ArbitrationPolicy",
    "Ask",
    "AskAnswered",
    "Cancel",
    "Command",
    "Engine",
    "EngineConfig",
    "Generate",
    "Input",
    "LeadAnticipation",
    "MessagesReceived",
    "SegmentGenerated",
    "SendToReactive",
    "UniformArbitration",
    "Wait",
    "WaitElapsed",
]
