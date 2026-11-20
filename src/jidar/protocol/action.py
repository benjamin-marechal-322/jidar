"""Le catalogue des actions participant → moteur (spec I.7, I.8,
conception 3.3), partagé par les deux voies : l'humain agit au présent,
le LLM propose une action à une frontière du futur anticipé.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Action(Enum):
    """Les actions du catalogue partagé (spec I.7, I.8) ; les valeurs sont les
    identifiants de la spécification. Les deux voies portent ce même
    catalogue : la voie réactive dans le message `ACTION`
    (`ParticipantAction`), la voie spéculative dans l'`Interruption`.
    """

    TAKE_FLOOR = "take_floor"
    STOP_SPEAKING = "stop_speaking"
    START_SILENCE = "start_silence"
    RAISE_HAND = "raise_hand"
    LOWER_HAND = "lower_hand"
    REQUEST_ASIDE = "request_aside"
    CANCEL_ASIDE_REQUEST = "cancel_aside_request"
    ASIDE_START = "aside_start"
    ASIDE_END = "aside_end"
    ASIDE_ADD = "aside_add"
    ASIDE_REMOVE = "aside_remove"


def payload_error(kind: Action, payload: object) -> str:
    """Ce qui ne va pas dans la charge utile d'une action (conception 3.3) :
    les participants d'un aparté qui commence, une liste de noms ; le
    participant ajouté ou retiré, un nom ; rien pour les autres actions.
    Chaîne vide si elle est bien formée — ce qui se contrôle sans contexte ;
    que les noms désignent des participants est l'affaire du transcript."""
    if not isinstance(payload, dict):
        return f"la charge utile de {kind.value} est un dictionnaire : {payload!r}"
    match kind:
        case Action.ASIDE_START:
            expected = {"participants"}
            names = payload.get("participants")
            ok = isinstance(names, list) and all(isinstance(name, str) for name in names)
        case Action.ASIDE_ADD | Action.ASIDE_REMOVE:
            expected = {"participant"}
            ok = isinstance(payload.get("participant"), str)
        case _:
            expected, ok = set(), True
    if set(payload) != expected or not ok:
        return f"charge utile invalide pour {kind.value} : {payload!r}"
    return ""


@dataclass(frozen=True)
class ParticipantAction:
    """Une action de la voie réactive : son espèce et son payload
    (`participants` pour `ASIDE_START`, `participant` pour `ASIDE_ADD` et
    `ASIDE_REMOVE`, vide sinon). Pas de frontière : l'humain agit au présent.
    La construction refuse une charge utile mal formée (`payload_error`).
    """

    kind: Action
    payload: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.kind, Action):
            raise ValueError(f"action inconnue : {self.kind!r}")
        error = payload_error(self.kind, self.payload)
        if error:
            raise ValueError(error)
