"""Le protocole entre le moteur et les participants (conception 3) : ce
qu'ils s'échangent, sans rien de ce qui joue. Le catalogue d'actions
(`action`), les opérations de copie (`operation`), la voie réactive des
humains (`reactive`, `relay`) et la voie spéculative des LLM
(`speculative`). Les participants eux-mêmes sont dans `jidar.participants`."""

from .action import Action, ParticipantAction
from .operation import ReplicaOperation, ReplicaOperationKind, apply_to_core
from .reactive import (
    EngineMessage,
    EngineMessageType,
    ParticipantMessage,
    ParticipantMessageType,
)
from .relay import BatchQueue, ReactiveParticipantRelay
from .speculative import Interruption, LlmSegment, RequestCancelled, SpeculativeParticipant

__all__ = [
    "Action",
    "BatchQueue",
    "EngineMessage",
    "EngineMessageType",
    "Interruption",
    "LlmSegment",
    "ParticipantAction",
    "ParticipantMessage",
    "ParticipantMessageType",
    "ReactiveParticipantRelay",
    "ReplicaOperation",
    "ReplicaOperationKind",
    "RequestCancelled",
    "SpeculativeParticipant",
    "apply_to_core",
]
