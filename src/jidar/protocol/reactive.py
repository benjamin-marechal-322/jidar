"""Messages de la voie réactive (conception 3.4) : du moteur vers un
participant (`EngineMessage`) et d'un participant vers le moteur
(`ParticipantMessage`)."""

from dataclasses import dataclass
from enum import Enum

from .action import ParticipantAction
from .operation import ReplicaOperation, ReplicaOperationKind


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


#: Les opérations qui défont du contenu : la voie réactive, qui ne reçoit que
#: du contenu entendu, n'en reçoit jamais (conception 3.1, 3.2).
_UNDOING = (
    ReplicaOperationKind.TRUNCATE,
    ReplicaOperationKind.REMOVE_ANNOTATION,
    ReplicaOperationKind.REMOVE_END,
)


@dataclass(frozen=True)
class EngineMessage:
    """Message du moteur vers un participant réactif. La voie est append-only :
    la construction refuse un `OPERATION` sans opération ou portant une
    troncature, le retrait d'une annotation ou d'une fin, et un `HAS_FLOOR` portant
    une donnée.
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
        if self.data.kind in _UNDOING:
            raise ValueError(
                "la voie réactive est append-only : ni troncature, "
                "ni retrait d'une annotation ou d'une fin"
            )


class ParticipantMessageType(Enum):
    """Les espèces de messages d'un participant réactif vers le moteur :

    - `LOCUTION` — un morceau de texte brut, par mots complets (`data` : le
      texte) ; seul celui qui a la parole en envoie ;
    - `ACTION` — une action du catalogue partagé (`data` : la
      `ParticipantAction`), dont la fin de parole (`stop_speaking`) et le
      pilotage d'un aparté par un MJ humain.
    """

    LOCUTION = "locution"
    ACTION = "action"


@dataclass(frozen=True)
class ParticipantMessage:
    """Message d'un participant réactif vers le moteur. La construction refuse
    une `LOCUTION` dont le texte n'est pas une chaîne (la chaîne vide est
    permise) et un `ACTION` qui ne porte pas une `ParticipantAction`.
    """

    type: ParticipantMessageType
    data: str | ParticipantAction

    def __post_init__(self) -> None:
        if self.type is ParticipantMessageType.LOCUTION:
            if not isinstance(self.data, str):
                raise ValueError(
                    "un message LOCUTION porte un morceau de texte"
                )
            return
        if not isinstance(self.data, ParticipantAction):
            raise ValueError(
                "un message ACTION porte une action du catalogue partagé"
            )
