"""Le protocole entre le moteur et les participants (conception 3) : le
catalogue d'actions, les opérations de copie, et les deux voies —
réactive (`reactive`, les humains) et spéculative (`speculative`, les
LLM)."""

from .action import ParticipantAction, ParticipantActionKind
from .operation import ReplicaOperation, ReplicaOperationKind, apply_to_core

__all__ = [
    "ParticipantAction",
    "ParticipantActionKind",
    "ReplicaOperation",
    "ReplicaOperationKind",
    "apply_to_core",
]
