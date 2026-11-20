"""Messages de la voie réactive (conception 3.4) : du moteur vers un
participant (`EngineMessage`) et d'un participant vers le moteur
(`ParticipantMessage`, une requête). Tout message porte un numéro, `seq`,
par participant et par sens (spec II.5)."""

from dataclasses import dataclass
from enum import Enum

from .action import ParticipantAction
from .operation import ReplicaOperation, ReplicaOperationKind


class EngineMessageType(Enum):
    """Les espèces de messages du moteur vers un participant réactif :

    - `OPERATION` — le transcript a changé : `data` porte la
      `ReplicaOperation` à appliquer à la copie ;
    - `REPLY` — la réponse à une requête (`Reply`) ;
    - `ERROR` — une erreur qui ne vise pas une requête (`ProtocolError`).

    Pas d'`ask` ni de `generate` : l'humain prend l'initiative de ses
    actions, que le moteur valide contre son propre état. La parole n'a pas
    de message : elle se lit dans la copie (spec II.5).
    """

    OPERATION = "operation"
    REPLY = "reply"
    ERROR = "error"


class Outcome(Enum):
    """Ce que devient une requête (spec II.5) : recevable (`ACCEPTED`) ou
    irrecevable (`REJECTED`) quand elle est traitée, puis, si elle est
    recevable, achevée (`COMPLETED`)."""

    ACCEPTED = "accepted"
    REJECTED = "rejected"
    COMPLETED = "completed"


class RejectReason(Enum):
    """Pourquoi une requête est irrecevable (spec II.5, conception 3.4).
    `BOUNDARY` — une frontière où l'action n'est pas permise — ne sert qu'à
    la voie spéculative : un humain agit au présent, et ses gestes sont
    inscrits à la première frontière permise."""

    MALFORMED = "malformed"
    INVALID_TEXT = "invalid_text"
    NOT_SPEAKING = "not_speaking"
    ALREADY_SPEAKING = "already_speaking"
    FROZEN = "frozen"
    GAME_MASTER_ONLY = "game_master_only"
    PLAYERS_ONLY = "players_only"
    ALREADY_SET = "already_set"
    ASIDE_STATE = "aside_state"
    BOUNDARY = "boundary"


class CompletionResult(Enum):
    """Ce qu'est devenue une requête achevée (spec II.5) :

    - `DONE` — effectuée : la coupure ou la fin de parole a eu lieu, le texte
      a été traité (ses ticks disent ce qui en a été diffusé) ;
    - `NO_EFFECT` — sans effet : une coupure a devancé la fin de parole, ou
      un geste contraire a annulé le geste qui attendait son inscription ;
    - `INSCRIBED` — le geste est inscrit, et le présent l'a atteint ;
    - `CANCELLED` — le geste a été annulé par un geste contraire avant
      d'être atteint.
    """

    DONE = "done"
    NO_EFFECT = "no_effect"
    INSCRIBED = "inscribed"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class TextTicks:
    """Ce qu'est devenu un texte : ses ticks diffusés, jetés, et leur total."""

    diffused: int
    discarded: int
    total: int

    def __post_init__(self) -> None:
        if min(self.diffused, self.discarded) < 0 or self.diffused + self.discarded != self.total:
            raise ValueError("ticks diffusés et jetés : positifs, de somme le total")


@dataclass(frozen=True)
class Completion:
    """L'achèvement d'une requête (spec II.5) : son résultat, les ticks d'un
    texte, et pour un geste annulé, le numéro de la requête qui l'a annulé."""

    result: CompletionResult
    ticks: TextTicks | None = None
    cancelled_by: int | None = None

    def __post_init__(self) -> None:
        if (self.cancelled_by is not None) != (self.result is CompletionResult.CANCELLED):
            raise ValueError("un geste annulé, et lui seul, porte la requête qui l'annule")


@dataclass(frozen=True)
class Reply:
    """La réponse à la requête n° `request` (spec II.5) : recevable ;
    irrecevable, avec sa raison et un détail lisible ; ou achevée, avec ce
    qu'elle est devenue."""

    request: int
    outcome: Outcome
    reason: RejectReason | None = None
    detail: str = ""
    completion: Completion | None = None

    def __post_init__(self) -> None:
        if (self.reason is not None) != (self.outcome is Outcome.REJECTED):
            raise ValueError("une requête irrecevable, et elle seule, porte sa raison")
        if (self.completion is not None) != (self.outcome is Outcome.COMPLETED):
            raise ValueError("une requête achevée, et elle seule, porte son achèvement")


@dataclass(frozen=True)
class ProtocolError:
    """Une erreur qui ne vise pas une requête (conception 3.4) : un message
    sans numéro valable, par exemple ; `seq` est le numéro fautif s'il y en
    a un."""

    detail: str
    seq: object = None


#: Les opérations qui défont du contenu : la voie réactive, qui ne reçoit que
#: du contenu diffusé, n'en reçoit jamais (conception 3.1, 3.2).
_UNDOING = (
    ReplicaOperationKind.TRUNCATE,
    ReplicaOperationKind.REMOVE_ANNOTATION,
    ReplicaOperationKind.REMOVE_END,
)

_ENGINE_DATA = {
    EngineMessageType.OPERATION: ReplicaOperation,
    EngineMessageType.REPLY: Reply,
    EngineMessageType.ERROR: ProtocolError,
}


@dataclass(frozen=True)
class EngineMessage:
    """Message du moteur vers un participant réactif, numéroté par le moteur
    (`seq`). La construction refuse une donnée qui ne correspond pas au type,
    et une opération qui défait du contenu : la voie est append-only."""

    type: EngineMessageType
    data: ReplicaOperation | Reply | ProtocolError
    seq: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.data, _ENGINE_DATA[self.type]):
            raise ValueError(
                f"un message {self.type.name} porte un {_ENGINE_DATA[self.type].__name__}"
            )
        if self.type is EngineMessageType.OPERATION and self.data.kind in _UNDOING:
            raise ValueError(
                "la voie réactive est append-only : ni troncature, "
                "ni retrait d'une annotation ou d'une fin"
            )


class ParticipantMessageType(Enum):
    """Les espèces de messages d'un participant réactif vers le moteur :

    - `LOCUTION` — un morceau de texte brut, par mots complets (`data` : le
      texte) ; seul celui qui a la parole en envoie, une fois sa locution
      ouverte dans sa copie ;
    - `ACTION` — une action du catalogue partagé (`data` : la
      `ParticipantAction`), dont la fin de parole (`stop_speaking`) et le
      pilotage d'un aparté par un MJ humain.
    """

    LOCUTION = "locution"
    ACTION = "action"


@dataclass(frozen=True)
class ParticipantMessage:
    """Message d'un participant réactif vers le moteur — une requête —,
    numéroté par le participant (`seq`) ; le moteur répond à un message sans
    numéro valable par une erreur. La construction refuse une `LOCUTION`
    dont le texte n'est pas une chaîne et un `ACTION` qui ne porte pas une
    `ParticipantAction`.
    """

    type: ParticipantMessageType
    data: str | ParticipantAction
    seq: int | None = None

    def __post_init__(self) -> None:
        if self.type is ParticipantMessageType.LOCUTION:
            if not isinstance(self.data, str):
                raise ValueError("un message LOCUTION porte un morceau de texte")
            return
        if not isinstance(self.data, ParticipantAction):
            raise ValueError("un message ACTION porte une action du catalogue partagé")
