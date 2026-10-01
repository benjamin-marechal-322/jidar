"""Le catalogue des actions participant → moteur (I.7, I.8, A.23) : les
actions interruptives que tout participant peut exercer, quelle que soit
sa voie — la voie humaine (temps réel, au présent) et la voie LLM
(anticipation, à un tick futur) partagent le même catalogue.

Raffinement de phase 2 documenté : le catalogue était dupliqué dans les
deux enums de voie (`ParticipantMessageType`, `InterruptionKind`) — il
est désormais une source unique. Les enums de voie ne pouvant hériter
d'un enum porteur de membres, la voie LLM le porte **tel quel**
(`InterruptionKind` est un alias de `ParticipantActionKind` — pas
d'enum séparé), et la voie humaine (`ParticipantMessageType`) y ajoute
le canal texte (`LOCUTION`, `STOP_SPEAKING`) — ses 9 valeurs partagées
réfèrent au catalogue (`ParticipantActionKind.<NOM>.value`) : les
valeurs ne sont écrites qu'une fois."""

from enum import Enum


class ParticipantActionKind(Enum):
    """Le catalogue des actions participant → moteur partagé par les deux
    voies (I.7, I.8) : prendre la parole, lever / baisser la main,
    demander / annuler une demande d'aparté (joueur), et les opérations
    propres au pilotage d'un aparté par le MJ (I.8) : déclencher,
    terminer, ajouter / retirer un participant. Noms en anglais,
    cohérents avec le catalogue I.7.

    La voie LLM le porte tel quel (`InterruptionKind`, alias — le texte
    LLM passe par la génération par segments, III.1, pas par ce
    catalogue) ; la voie humaine y ajoute le canal texte
    (`ParticipantMessageType` : `LOCUTION`, `STOP_SPEAKING` — ses 9
    valeurs partagées réfèrent à ce catalogue, source unique)."""

    TAKE_FLOOR = "take_floor"
    RAISE_HAND = "raise_hand"
    LOWER_HAND = "lower_hand"
    REQUEST_ASIDE = "request_aside"
    CANCEL_ASIDE_REQUEST = "cancel_aside_request"
    ASIDE_START = "aside_start"
    ASIDE_END = "aside_end"
    ASIDE_ADD = "aside_add"
    ASIDE_REMOVE = "aside_remove"
