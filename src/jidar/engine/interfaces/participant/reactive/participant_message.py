from dataclasses import dataclass
from enum import Enum
from typing import Any


class ParticipantMessageType(Enum):
    ...


@dataclass
class ParticipantMessage:
    type: ParticipantMessageType
    data: Any
