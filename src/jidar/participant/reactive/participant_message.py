from dataclasses import dataclass
from enum import Enum
from typing import Any


class ParticipantMessageType(Enum):
    """Opérations participant → moteur de la voie réactive (A.23), en
    anglais : `LOCUTION` (le texte du chunk — le drapeau `fin` est retiré
    : la fin de parole n'est plus un attribut du dernier chunk),
    `STOP_SPEAKING` (l'arrêt de parole explicite), `TAKE_FLOOR`,
    `RAISE_HAND`, `LOWER_HAND`, `REQUEST_ASIDE`,
    `CANCEL_ASIDE_REQUEST`.

    Raffinement de phase 2 documenté : les noms sont en anglais
    (cohérence avec le catalogue I.7 et la voie LLM, `InterruptionKind`),
    l'arrêt de parole est un message explicite (`STOP_SPEAKING` — la
    locution ouverte est close, le silence paramétré du moteur suit ; la
    fin de parole ne modifie pas le contenu du transcript — pas de coupure
    au présent), et l'annulation d'une demande d'aparté en attente
    (`CANCEL_ASIDE_REQUEST`, I.7 : l'annotation `ASIDE_REQUEST_CANCEL` est
    visible uniquement du MJ et du demandeur) a été ajoutée. L'humain
    prend l'initiative pour les interruptions — pas de `ask` : le moteur
    valide contre son propre état au présent (I.7), sans être obligé de
    les accepter."""

    LOCUTION = "locution"
    STOP_SPEAKING = "stop_speaking"
    TAKE_FLOOR = "take_floor"
    RAISE_HAND = "raise_hand"
    LOWER_HAND = "lower_hand"
    REQUEST_ASIDE = "request_aside"
    CANCEL_ASIDE_REQUEST = "cancel_aside_request"


@dataclass
class ParticipantMessage:
    """Message d'un participant vers le moteur (A.23).

    `data` : le texte du chunk pour `LOCUTION`, `None` sinon."""

    type: ParticipantMessageType
    data: Any
