"""Messages d'un participant réactif vers le moteur (conception 3.4)."""

from dataclasses import dataclass
from enum import Enum

from jidar.participant.action import ParticipantAction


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
