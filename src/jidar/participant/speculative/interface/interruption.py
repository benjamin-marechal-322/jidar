"""Actions proposées par un participant LLM (conception 3.5) : la voie
spéculative porte le catalogue partagé tel quel (`InterruptionKind` est
l'alias de `ParticipantActionKind`) ; le texte LLM passe par la
génération par segments, pas par ce catalogue.
"""

from dataclasses import dataclass, field
from typing import Any

from jidar.participant.action import ParticipantActionKind

InterruptionKind = ParticipantActionKind


@dataclass(frozen=True)
class Interruption:
    """Une action proposée par un LLM en réponse à une demande (spec III.2).

    `boundary` est la frontière de l'événement interrogé où l'action se
    joue — à l'issue du tick `boundary - 1` ; pour une demande sur le lot
    `[start, end[`, elle est dans `]start, end]`. Le moteur coupe au marqueur
    `(événement, boundary)`. `payload` : celui de l'action (conception 3.3).
    """

    boundary: int
    kind: InterruptionKind
    payload: dict[str, Any] = field(default_factory=dict)
