from dataclasses import dataclass
from enum import Enum
from typing import Any


class ParticipantMessageType(Enum):
    """Opérations participant → moteur du protocole uniforme (A.23) :
    `action(tick, type)` ou « ne pas agir », `locution(contenu, fin?)`,
    `prendre_parole`, `lever_main`."""

    ACTION = "action"
    LOCUTION = "locution"
    PRENDRE_PAROLE = "prendre_parole"
    LEVER_MAIN = "lever_main"


@dataclass
class ParticipantMessage:
    """Message d'un participant vers le moteur (A.23)."""

    type: ParticipantMessageType
    data: Any
