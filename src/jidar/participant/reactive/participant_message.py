from dataclasses import dataclass
from enum import Enum
from typing import Any


class ParticipantMessageType(Enum):
    SPEECH = "speech"
    RAISE_HAND = "raise_hand"
    LOWER_HAND = "lower_hand"
    ASIDE_REQUEST = "aside_request"
    ASIDE_REQUEST_CANCEL = "aside_request_cancel"


@dataclass
class ParticipantMessage:
    type: ParticipantMessageType
    data: Any
