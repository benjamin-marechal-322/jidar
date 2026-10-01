from dataclasses import dataclass
from enum import Enum

from jidar.participant.operation import ReplicaOperation, ReplicaOperationKind


class EngineMessageType(Enum):
    """Opérations moteur → participant de la voie réactive (A.23) : deux
    espèces de messages.

    `OPERATION` : le transcript a changé — `data` porte la
    `ReplicaOperation` du cœur elle-même (miroir A.24 — le même objet que
    la voie LLM : même opération, mêmes payloads, même contenu canonique).
    `HAS_FLOOR` : « tu as la parole » — `data` est `None` (message sans
    donnée) : le participant réactif envoie alors un ou plusieurs messages
    de texte (`locution`).

    Le contrat append-only de la voie réactive est garanti au construit
    (voir `EngineMessage`) : la voie ne reçoit jamais de troncature
    (A.23). Pas d'`ASK` : le participant réactif prend l'initiative pour
    les interruptions — le moteur valide contre son propre état sans
    demander, et n'est pas obligé d'accepter (I.7). Pas de `GENERATE` :
    remplacé par `HAS_FLOOR`. Le moteur n'émet que ces messages, et
    uniquement sur le `ReactiveParticipantRelay`."""

    OPERATION = "operation"
    HAS_FLOOR = "has_floor"


@dataclass
class EngineMessage:
    """Message du moteur vers un participant réactif (A.23).

    `data` porte la `ReplicaOperation` du cœur (miroir A.24 — le même
    objet que la voie LLM) pour `OPERATION` ; `None` pour `HAS_FLOOR`
    (message sans donnée — « tu as la parole »).

    Contrat append-only (A.23) : la voie réactive ne reçoit jamais de
    troncature — le constructeur rejette fail-fast un `OPERATION` sans
    `ReplicaOperation`, un `OPERATION` portant une opération de kind
    `TRUNCATE`, et un `HAS_FLOOR` portant une donnée."""

    type: EngineMessageType
    data: ReplicaOperation | None

    def __post_init__(self) -> None:
        if self.type is EngineMessageType.HAS_FLOOR:
            if self.data is not None:
                raise ValueError(
                    "un message HAS_FLOOR ne porte pas de donnée (A.23)"
                )
            return
        if not isinstance(self.data, ReplicaOperation):
            raise ValueError(
                "un message OPERATION porte une ReplicaOperation (A.24)"
            )
        if self.data.kind is ReplicaOperationKind.TRUNCATE:
            raise ValueError(
                "la voie réactive est append-only : jamais de "
                "troncature (A.23)"
            )
