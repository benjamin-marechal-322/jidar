"""Interruptions LLM (A.23, I.7) : les actions qu'un LLM propose sur un
tick du transcript — raffinement de phase 2 du squelette de phase 1 (le
squelette déclarait un enum vide : l'action porte désormais le tick qu'elle
suit, son espèce et son payload, et la réponse de l'ask est asynchrone,
marquée de la version du transcript)."""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class InterruptionKind(Enum):
    """Espèces d'actions interruptives (I.7, A.23) : prendre la parole,
    lever / baisser la main, demander un aparté (joueur), et les actions
    propres au pilotage d'un aparté par un MJ agent (I.8) : déclencher,
    terminer, ajouter / retirer un participant. Noms en anglais,
    cohérents avec le catalogue I.7 et la voie réactive
    (`ParticipantMessageType`, A.23)."""

    TAKE_FLOOR = "take_floor"
    RAISE_HAND = "raise_hand"
    LOWER_HAND = "lower_hand"
    REQUEST_ASIDE = "request_aside"
    ASIDE_START = "aside_start"
    ASIDE_END = "aside_end"
    ASIDE_ADD = "aside_add"
    ASIDE_REMOVE = "aside_remove"


@dataclass(frozen=True)
class Interruption:
    """Action interruptive proposée par un LLM (A.23).

    `tick` est le tick de l'événement interrogé que l'action **suit** —
    l'action se joue au point de coupure après ce tick, comme la position
    d'une annotation (A.17 : le tick k que l'action ferme). C'est un index
    local dans l'événement (l'intervalle de l'ask est [start, end[ en
    ticks de l'événement), pas un tick absolu : le moteur le positionne
    avec le tick absolu de l'événement (A.19). `payload` porte les données
    structurées de l'action (apartés : `participants`, `participant`,
    `reveal_level`, `reveal_participants` — I.8).
    """

    tick: int
    kind: InterruptionKind
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class LlmResponse:
    """Réponse d'un LLM au `ask` du moteur (A.23) : les actions
    interruptives de l'événement interrogé, marquées de la version du
    transcript au moment de la question.

    La réponse est asynchrone (le LLM répond dans un thread séparé,
    A.23) : le moteur la collecte (`poll_responses`) et la **rejette si le
    transcript a changé depuis la question** (réponse obsolète, A.23) —
    le contrôle est la version, pas un marqueur à reconstruire.
    """

    version: int
    event_index: int
    actions: tuple[Interruption, ...] = ()
