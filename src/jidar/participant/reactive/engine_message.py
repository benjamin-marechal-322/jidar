from dataclasses import dataclass
from enum import Enum
from typing import Any


class EngineMessageType(Enum):
    VIEW_UPDATE = "view_update"
    ASK_ACTION = "ask_action"
    ASIDE_WAIT_SIGNAL = "aside_wait_signal"


@dataclass
class EngineMessage:
    type: EngineMessageType
    data: Any
