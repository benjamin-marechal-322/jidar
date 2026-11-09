"""Messages d'un participant réactif vers le moteur (conception 3.4)."""

from dataclasses import dataclass
from enum import Enum

from jidar.participant.action import ParticipantAction


class ParticipantMessageType(Enum):
    """Les espèces de messages d'un participant réactif vers le moteur :

    - `LOCUTION` — un morceau de texte brut, par mots complets (`data` : le
      texte) ; seul celui qui a la parole en envoie ;
    - `STOP_SPEAKING` — fin de la parole, sans donnée ;
    - `ACTION` — une action du catalogue partagé (`data` : la
      `ParticipantAction`), dont le pilotage d'un aparté par un MJ humain.
    """

    LOCUTION = "locution"
    STOP_SPEAKING = "stop_speaking"
    ACTION = "action"


@dataclass
class ParticipantMessage:
    """Message d'un participant réactif vers le moteur. La construction refuse
    un `STOP_SPEAKING` portant une donnée, une `LOCUTION` dont le texte n'est
    pas une chaîne (la chaîne vide est permise) et un `ACTION` qui ne porte
    pas une `ParticipantAction`.
    """

    type: ParticipantMessageType
    data: str | ParticipantAction | None

    def __post_init__(self) -> None:
        if self.type is ParticipantMessageType.STOP_SPEAKING:
            if self.data is not None:
                raise ValueError(
                    "un message STOP_SPEAKING ne porte pas de donnée"
                )
            return
        if self.type is ParticipantMessageType.LOCUTION:
            if not isinstance(self.data, str):
                raise ValueError(
                    "un message LOCUTION porte le texte du chunk"
                )
            return
        if not isinstance(self.data, ParticipantAction):
            raise ValueError(
                "un message ACTION porte une action du catalogue partagé "
                "(I.7, I.8)"
            )
