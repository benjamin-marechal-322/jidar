"""Le catalogue des actions participant → moteur (I.7, I.8, A.23) : les
actions interruptives que tout participant peut exercer, quelle que soit
sa voie — la voie humaine (temps réel, au présent) et la voie LLM
(anticipation, à un tick futur) partagent le même catalogue.

Raffinement de phase 2 documenté : le catalogue était dupliqué dans les
deux enums de voie (`ParticipantMessageType`, `InterruptionKind`) — il
est désormais une source unique. La voie LLM le porte **tel quel**
(`InterruptionKind` est un alias de `ParticipantActionKind` — pas
d'enum séparé), et la voie humaine (`ParticipantMessageType`) y ajoute
le canal texte (`LOCUTION`, `STOP_SPEAKING`) : le catalogue y est porté
par le message `ACTION` — l'espèce est le champ `kind` de
`ParticipantAction` (miroir de l'`Interruption` de la voie LLM, sans le
tick) — les espèces ne sont écrites qu'une fois."""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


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
    (`ParticipantMessageType` : `LOCUTION`, `STOP_SPEAKING`) et le porte
    dans le message `ACTION` (`ParticipantAction.kind` — source
    unique)."""

    TAKE_FLOOR = "take_floor"
    RAISE_HAND = "raise_hand"
    LOWER_HAND = "lower_hand"
    REQUEST_ASIDE = "request_aside"
    CANCEL_ASIDE_REQUEST = "cancel_aside_request"
    ASIDE_START = "aside_start"
    ASIDE_END = "aside_end"
    ASIDE_ADD = "aside_add"
    ASIDE_REMOVE = "aside_remove"


@dataclass(frozen=True)
class ParticipantAction:
    """Action du catalogue partagé portée par le message `ACTION` de la
    voie humaine (I.7, I.8, A.23) — miroir de l'`Interruption` de la
    voie LLM, sans le tick : l'humain agit immédiatement au présent,
    pas à un tick futur. `payload` porte les données structurées de
    l'action (clés filaires des apartés, I.8 : `participants`,
    `reveal_level`, `participant`) — `reveal_participants` n'est pas une
    clé du payload : le moteur la remplit sur l'événement `ASIDE_END`
    (historique de l'aparté, I.8, A.22) — vide sinon."""

    kind: ParticipantActionKind
    payload: dict[str, Any] = field(default_factory=dict)
