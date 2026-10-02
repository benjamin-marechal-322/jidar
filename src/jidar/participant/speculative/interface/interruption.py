"""Interruptions LLM (A.23, I.7) : les actions qu'un LLM propose sur un
tick du transcript — raffinement de phase 2 du squelette de phase 1 (le
squelette déclarait un enum vide : l'action porte désormais le tick qu'elle
suit, son espèce et son payload).

La voie LLM porte exactement le catalogue partagé des actions
participant → moteur (`ParticipantActionKind`, I.7, I.8) :
`InterruptionKind` en est l'alias — pas d'enum séparé (le texte LLM ne
passe pas par ce canal : la génération par segments, III.1)."""

from dataclasses import dataclass, field
from typing import Any

from jidar.participant.action import ParticipantActionKind

InterruptionKind = ParticipantActionKind


@dataclass(frozen=True)
class Interruption:
    """Action interruptive proposée par un LLM (A.23).

    `tick` est le tick de l'événement interrogé que l'action **suit** —
    l'action se joue au point de coupure après ce tick, comme la position
    d'une annotation (A.17 : le tick k que l'action ferme). C'est un index
    local dans l'événement (l'intervalle de l'ask est [start, end[ en
    ticks de l'événement), pas un tick absolu : le moteur le positionne
    avec le tick absolu de l'événement (A.19). `payload` porte les données
    structurées de l'action (clés filaires des apartés, I.8 :
    `participants`, `reveal_level`, `participant`) — `reveal_participants`
    n'est pas une clé du payload : le moteur la remplit sur l'événement
    `ASIDE_END` (historique de l'aparté, I.8, A.22).
    """

    tick: int
    kind: InterruptionKind
    payload: dict[str, Any] = field(default_factory=dict)
