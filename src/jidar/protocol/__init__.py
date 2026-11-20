"""Le protocole entre le moteur et les participants (conception 3) : ce
qu'ils s'échangent, sans rien de ce qui joue. Le catalogue d'actions
(`action`), les opérations de copie (`operation`), la voie réactive des
humains (`reactive`, `relay`) et la voie spéculative des LLM
(`speculative`). Les participants eux-mêmes sont dans `jidar.participants`."""

from .action import Action, ParticipantAction
from .operation import ReplicaOperation, ReplicaOperationKind, apply_to_core
from .reactive import (
    Completion,
    CompletionResult,
    EngineMessage,
    EngineMessageType,
    Outcome,
    ParticipantMessage,
    ParticipantMessageType,
    ProtocolError,
    RejectReason,
    Reply,
    TextTicks,
)
from .relay import BatchQueue, ReactiveParticipantRelay
from .sequence import InOrder, is_valid_seq
from .speculative import Interruption, LlmSegment, RequestCancelled, SpeculativeParticipant

__all__ = [
    "Action",
    "BatchQueue",
    "Completion",
    "CompletionResult",
    "EngineMessage",
    "EngineMessageType",
    "InOrder",
    "Interruption",
    "LlmSegment",
    "Outcome",
    "ParticipantAction",
    "ParticipantMessage",
    "ParticipantMessageType",
    "ProtocolError",
    "ReactiveParticipantRelay",
    "RejectReason",
    "Reply",
    "ReplicaOperation",
    "ReplicaOperationKind",
    "RequestCancelled",
    "SpeculativeParticipant",
    "TextTicks",
    "apply_to_core",
    "is_valid_seq",
]
