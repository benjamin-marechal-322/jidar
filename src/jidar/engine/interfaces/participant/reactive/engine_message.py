from dataclasses import dataclass
from enum import Enum
from typing import Any


class EngineMessageType(Enum):
    ...


@dataclass
class EngineMessage:
    type: EngineMessageType
    data: Any
