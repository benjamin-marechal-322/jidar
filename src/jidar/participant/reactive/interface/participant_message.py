from dataclasses import dataclass
from enum import Enum
from typing import Any

from jidar.participant.action import ParticipantActionKind


class ParticipantMessageType(Enum):
    """Opérations participant → moteur de la voie réactive (A.23) : le
    catalogue d'actions partagé (I.7, I.8) — les 9 valeurs partagées
    réfèrent à `ParticipantActionKind` (source unique, pas de
    duplication des valeurs) — plus le canal texte de la voie humaine :
    `LOCUTION` (le texte du chunk — le drapeau `fin` est retiré : la
    fin de parole n'est plus un attribut du dernier chunk) et
    `STOP_SPEAKING` (l'arrêt de parole explicite — la locution ouverte
    est close, le silence paramétré du moteur suit ; la fin de parole
    ne modifie pas le contenu du transcript — pas de coupure au
    présent).

    L'humain prend l'initiative pour les interruptions — pas de `ask` :
    le moteur valide contre son propre état au présent (I.7), sans être
    obligé de les accepter. Un humain MJ pilote l'aparté par les mêmes
    opérations qu'un MJ LLM (`ASIDE_START`, `ASIDE_END`, `ASIDE_ADD`,
    `ASIDE_REMOVE`, I.8) : le payload est le dict de l'action LLM
    (`participants`, `reveal_level`, `participant`)."""

    LOCUTION = "locution"
    STOP_SPEAKING = "stop_speaking"
    TAKE_FLOOR = ParticipantActionKind.TAKE_FLOOR.value
    RAISE_HAND = ParticipantActionKind.RAISE_HAND.value
    LOWER_HAND = ParticipantActionKind.LOWER_HAND.value
    REQUEST_ASIDE = ParticipantActionKind.REQUEST_ASIDE.value
    CANCEL_ASIDE_REQUEST = ParticipantActionKind.CANCEL_ASIDE_REQUEST.value
    ASIDE_START = ParticipantActionKind.ASIDE_START.value
    ASIDE_END = ParticipantActionKind.ASIDE_END.value
    ASIDE_ADD = ParticipantActionKind.ASIDE_ADD.value
    ASIDE_REMOVE = ParticipantActionKind.ASIDE_REMOVE.value


@dataclass
class ParticipantMessage:
    """Message d'un participant vers le moteur (A.23).

    `data` : le texte du chunk pour `LOCUTION`, le payload dict de
    l'action pour les opérations d'aparté (`ASIDE_START`, `ASIDE_END`,
    `ASIDE_ADD`, `ASIDE_REMOVE` — I.8), `None` sinon."""

    type: ParticipantMessageType
    data: Any
