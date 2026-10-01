from dataclasses import dataclass
from enum import Enum

from jidar.participant.action import ParticipantAction


class ParticipantMessageType(Enum):
    """Opérations participant → moteur de la voie réactive (A.23) : trois
    espèces de messages.

    `LOCUTION` : le canal texte — `data` porte le texte du chunk
    (le drapeau `fin` est retiré : la fin de parole n'est plus un
    attribut du dernier chunk). `STOP_SPEAKING` : l'arrêt de parole
    explicite (message sans donnée) — la locution ouverte est close, le
    silence paramétré du moteur suit ; la fin de parole ne modifie pas
    le contenu du transcript (pas de coupure au présent). `ACTION` :
    une action du catalogue partagé (`ParticipantActionKind`, I.7, I.8)
    — `data` porte l'action (espèce + payload), miroir du message
    `OPERATION` de la voie moteur.

    L'humain prend l'initiative pour les interruptions — pas de `ask` :
    le moteur valide contre son propre état au présent (I.7), sans être
    obligé de les accepter. Un humain MJ pilote l'aparté par les mêmes
    opérations qu'un MJ LLM (`ASIDE_START`, `ASIDE_END`, `ASIDE_ADD`,
    `ASIDE_REMOVE`, I.8) : le payload est le dict de l'action LLM
    (`participants`, `reveal_level`, `participant` — `reveal_participants`
    n'est pas une clé du payload : le moteur la remplit sur l'événement
    `ASIDE_END`, historique de l'aparté, I.8, A.22)."""

    LOCUTION = "locution"
    STOP_SPEAKING = "stop_speaking"
    ACTION = "action"


@dataclass
class ParticipantMessage:
    """Message d'un participant vers le moteur (A.23).

    `data` : le texte du chunk (`str`) pour `LOCUTION`, l'action du
    catalogue partagé (`ParticipantAction` — espèce + payload) pour
    `ACTION`, `None` pour `STOP_SPEAKING` (message sans donnée).

    Le constructeur rejette fail-fast (miroir du contrat de la voie
    moteur, `EngineMessage`) : un `STOP_SPEAKING` portant une donnée, un
    `LOCUTION` dont le texte n'est pas un `str` (le `str` vide est permis
    — la locution vide est un fail-soft moteur, I.4), un `ACTION` ne
    portant pas une action du catalogue (I.7, I.8)."""

    type: ParticipantMessageType
    data: str | ParticipantAction | None

    def __post_init__(self) -> None:
        if self.type is ParticipantMessageType.STOP_SPEAKING:
            if self.data is not None:
                raise ValueError(
                    "un message STOP_SPEAKING ne porte pas de donnée (A.23)"
                )
            return
        if self.type is ParticipantMessageType.LOCUTION:
            if not isinstance(self.data, str):
                raise ValueError(
                    "un message LOCUTION porte le texte du chunk (A.23, I.4)"
                )
            return
        if not isinstance(self.data, ParticipantAction):
            raise ValueError(
                "un message ACTION porte une action du catalogue partagé "
                "(I.7, I.8)"
            )
