"""Messages du moteur vers un participant réactif (conception 3.4)."""

from dataclasses import dataclass
from enum import Enum

from jidar.participant.operation import ReplicaOperation, ReplicaOperationKind


class EngineMessageType(Enum):
    """Les deux espèces de messages du moteur vers un participant réactif :

    - `OPERATION` — le transcript a changé : `data` porte la
      `ReplicaOperation` à appliquer à la copie ;
    - `HAS_FLOOR` — « tu as la parole », sans donnée : le moteur accorde la
      parole demandée par `take_floor`.

    Pas d'`ask` ni de `generate` : l'humain prend l'initiative de ses
    actions, que le moteur valide contre son propre état.
    """

    OPERATION = "operation"
    HAS_FLOOR = "has_floor"


@dataclass
class EngineMessage:
    """Message du moteur vers un participant réactif. La voie est append-only :
    la construction refuse un `OPERATION` sans opération ou portant une
    troncature, et un `HAS_FLOOR` portant une donnée.
    """

    type: EngineMessageType
    data: ReplicaOperation | None

    def __post_init__(self) -> None:
        if self.type is EngineMessageType.HAS_FLOOR:
            if self.data is not None:
                raise ValueError(
                    "un message HAS_FLOOR ne porte pas de donnée"
                )
            return
        if not isinstance(self.data, ReplicaOperation):
            raise ValueError(
                "un message OPERATION porte une ReplicaOperation"
            )
        if self.data.kind is ReplicaOperationKind.TRUNCATE:
            raise ValueError(
                "la voie réactive est append-only : jamais de "
                "troncature"
            )
