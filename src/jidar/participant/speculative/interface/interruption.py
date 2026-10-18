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

    `boundary` est la frontière de l'événement interrogé où l'action se
    joue : la frontière b est le moment entre le tick b - 1 et le tick b
    (ticks numérotés à partir de 0) — l'action se joue à l'issue du tick
    b - 1, et le moteur coupe au marqueur `(événement, b)`. Pour une ask
    sur le lot des ticks `[start, end[`, la frontière est dans
    `]start, end]` : l'action suit un tick du lot. C'est une frontière
    locale à l'événement, pas un tick absolu : le moteur la positionne
    avec le tick absolu de l'événement (A.19). `payload` porte les
    données structurées de l'action (clés filaires des apartés, I.8 :
    `participants`, `reveal_level`, `participant`) —
    `reveal_participants` n'est pas une clé du payload : le moteur la
    remplit sur l'événement `ASIDE_END` (historique de l'aparté, I.8,
    A.22).
    """

    boundary: int
    kind: InterruptionKind
    payload: dict[str, Any] = field(default_factory=dict)
