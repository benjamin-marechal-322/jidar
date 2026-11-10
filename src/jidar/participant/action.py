"""Le catalogue des actions participant → moteur (spec I.7, I.8,
conception 3.3), partagé par les deux voies : l'humain agit au présent,
le LLM propose une action à une frontière du futur anticipé.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class ParticipantActionKind(Enum):
    """Les actions du catalogue partagé (spec I.7, I.8) ; les valeurs sont les
    identifiants de la spécification. La voie spéculative le porte tel quel
    (`InterruptionKind` en est l'alias) ; la voie réactive le porte dans le
    message `ACTION`.
    """

    TAKE_FLOOR = "take_floor"
    STOP_SPEAKING = "stop_speaking"
    START_SILENCE = "start_silence"
    RAISE_HAND = "raise_hand"
    LOWER_HAND = "lower_hand"
    REQUEST_ASIDE = "request_aside"
    CANCEL_ASIDE_REQUEST = "cancel_aside_request"
    ASIDE_START = "aside_start"
    ASIDE_END = "aside_end"
    ASIDE_ADD = "aside_add"
    ASIDE_REMOVE = "aside_remove"


@dataclass(frozen=True)
class ParticipantAction:
    """Une action de la voie réactive : son espèce et son payload
    (`participants` pour `ASIDE_START`, `participant` pour `ASIDE_ADD` et
    `ASIDE_REMOVE`, vide sinon). Pas de frontière : l'humain agit au présent.
    """

    kind: ParticipantActionKind
    payload: dict[str, Any] = field(default_factory=dict)
