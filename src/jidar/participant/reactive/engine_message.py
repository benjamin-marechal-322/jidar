from dataclasses import dataclass
from enum import Enum
from typing import Any


class EngineMessageType(Enum):
    """Opérations moteur → participant de la voie réactive (A.23) : le
    miroir des opérations de données du cœur du transcript — mêmes noms et
    mêmes payloads que le `data` de la `ReplicaOperation` correspondante
    (`add_event`, `add_locution`, `extend_locution`, `add_silence`,
    `extend_silence`, `add_annotation`, `add_document`, `skip_event`) —
    plus `HAS_FLOOR` (« tu as la parole ») : le participant réactif envoie
    alors un ou plusieurs messages de texte (`locution`).

    Pas de `TRUNCATE` : le participant réactif ne revient pas en arrière —
    la voie est append-only, jamais de troncature (A.23). Pas d'`ASK` :
    le participant réactif prend l'initiative pour les interruptions —
    le moteur valide contre son propre état sans demander, et n'est pas
    obligé d'accepter (I.7). Pas de `GENERATE` : remplacé par
    `HAS_FLOOR`. Le moteur n'émet que ces messages, et uniquement sur le
    `ReactiveParticipantRelay`."""

    ADD_EVENT = "add_event"
    ADD_LOCUTION = "add_locution"
    EXTEND_LOCUTION = "extend_locution"
    ADD_SILENCE = "add_silence"
    EXTEND_SILENCE = "extend_silence"
    ADD_ANNOTATION = "add_annotation"
    ADD_DOCUMENT = "add_document"
    SKIP_EVENT = "skip_event"
    HAS_FLOOR = "has_floor"


@dataclass
class EngineMessage:
    """Message du moteur vers un participant réactif (A.23).

    `data` est le payload de l'opération du cœur correspondante (identique
    au `data` de la `ReplicaOperation` de même nom) ; `None` pour
    `HAS_FLOOR` (sans donnée — « tu as la parole »)."""

    type: EngineMessageType
    data: Any
