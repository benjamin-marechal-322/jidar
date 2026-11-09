"""Les signaux du moteur sans entrées-sorties (conception 4.6) : les
événements qu'il reçoit et les ordres qu'il émet. Un pilote exécute les
ordres et rapporte les événements."""

from dataclasses import dataclass

from jidar.participant.operation import ReplicaOperation
from jidar.participant.reactive import EngineMessage, ParticipantMessage
from jidar.participant.speculative import Interruption, LlmSegment

# --- Événements reçus par le moteur -----------------------------------------


@dataclass(frozen=True)
class MessagesReceived:
    """Les messages des participants réactifs arrivés depuis le dernier
    relevé, dans leur ordre d'arrivée : des paires (participant, message).
    Des prises de parole d'un même relevé sont simultanées."""

    messages: tuple[tuple[str, ParticipantMessage], ...]


@dataclass(frozen=True)
class AskAnswered:
    """La réponse à la demande d'action n° `request_id`."""

    request_id: int
    actions: tuple[Interruption, ...]


@dataclass(frozen=True)
class SegmentGenerated:
    """La réponse à la demande de génération n° `request_id`."""

    request_id: int
    segment: LlmSegment


@dataclass(frozen=True)
class WaitElapsed:
    """L'attente de rythme n° `wait_id` est écoulée."""

    wait_id: int


Input = MessagesReceived | AskAnswered | SegmentGenerated | WaitElapsed

# --- Ordres émis par le moteur ----------------------------------------------


@dataclass(frozen=True)
class SendToReactive:
    """Envoyer un message sur le relais d'un participant réactif."""

    participant_id: str
    message: EngineMessage


@dataclass(frozen=True)
class ApplyToSpeculative:
    """Appliquer une opération à la copie d'un participant spéculatif."""

    participant_id: str
    operation: ReplicaOperation


@dataclass(frozen=True)
class Ask:
    """Demander à un participant spéculatif s'il veut agir sur le lot
    `[start, end[` de l'événement `event_index` (demande n° `request_id`)."""

    request_id: int
    participant_id: str
    event_index: int
    start: int
    end: int


@dataclass(frozen=True)
class Generate:
    """Demander à un participant spéculatif le segment suivant de sa
    locution (demande n° `request_id`)."""

    request_id: int
    participant_id: str


@dataclass(frozen=True)
class Cancel:
    """Annuler la demande n° `request_id` si elle n'a pas commencé ; sa
    réponse éventuelle sera ignorée."""

    request_id: int


@dataclass(frozen=True)
class Wait:
    """Attendre `seconds` secondes, puis rapporter `WaitElapsed(wait_id)`."""

    wait_id: int
    seconds: float


Command = SendToReactive | ApplyToSpeculative | Ask | Generate | Cancel | Wait
