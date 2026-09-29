from dataclasses import dataclass
from enum import Enum
from typing import Any


class EngineMessageType(Enum):
    """Opérations moteur → participant du protocole uniforme (A.23) :
    `append(événement)` (contenu par blocs, dès l'ajout),
    `truncate(marqueur)`, `ask(événement, ticks[a,b[))` (« veux-tu agir ? »),
    `generate()` (« que veux-tu dire ? »)."""

    APPEND = "append"
    TRUNCATE = "truncate"
    ASK = "ask"
    GENERATE = "generate"


@dataclass
class EngineMessage:
    """Message du moteur vers un participant (A.23)."""

    type: EngineMessageType
    data: Any
