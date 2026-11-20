"""Participant réactif scripté (phase 2, conception 3.6).

Il tient la place d'un humain derrière son relais, le seul canal avec le
moteur : il numérote ses requêtes, remet dans l'ordre les messages du
moteur, applique à sa copie du transcript les opérations reçues (contenu
commité, append-only), garde les réponses, et émet les messages de son
script quand sa copie atteint leur marqueur. Comme l'interface, il
attend, après une prise de parole, que sa locution apparaisse dans sa
copie pour envoyer son texte (spec II.1). La phase 3
branchera l'IHM réelle sur le même relais.
"""

import threading
from collections.abc import Sequence
from dataclasses import dataclass, replace

from jidar.protocol import (
    Action,
    EngineMessageType,
    InOrder,
    Outcome,
    ParticipantMessage,
    ParticipantMessageType,
    ProtocolError,
    ReactiveParticipantRelay,
    ReplicaOperation,
    ReplicaOperationKind,
    Reply,
    apply_to_core,
)
from jidar.transcript import EventType, Marker, Participant, TranscriptCore


@dataclass(frozen=True)
class HumanScriptStep:
    """Étape du script : le message à émettre dès que la copie du participant
    couvre le marqueur `at` — le participant réagit à ce qu'il a perçu.

    Le marqueur `(-1, 0)`, le départ, est toujours couvert ; `(i, b)`
    l'est quand l'événement i existe dans la copie avec au moins b ticks. Un
    slot `SKIP` dure 0 tick : une étape calée sur `(i, b > 0)` d'un slot
    `SKIP` n'est jamais émise. Domaine vérifié à la construction : `(-1, 0)`
    ou `i >= 0, b >= 0`.
    """

    at: Marker
    message: ParticipantMessage

    def __post_init__(self) -> None:
        if self.at.event_index < -1 or self.at.boundary < 0:
            raise ValueError(
                "le marqueur est hors du domaine ((-1, 0) ou i >= 0, t >= 0)"
            )
        if self.at.event_index == -1 and self.at.boundary != 0:
            raise ValueError("le marqueur du départ est (-1, 0)")


class ScriptedReactiveParticipant:
    """Participant réactif scripté, déterministe, derrière son relais.

    Sa copie est un cœur de transcript qui ne reçoit que le contenu commité,
    sans jamais de troncature. Ses messages sont scriptés sur des marqueurs
    du transcript : une étape est émise quand la copie couvre son marqueur,
    une seule fois, dans l'ordre du script (script non décroissant, vérifié à
    la construction). Après un `TAKE_FLOOR`, un texte attend — et les étapes
    qui le suivent avec lui — que la copie montre la locution du
    participant ouverte.
    """

    def __init__(
        self,
        relay: ReactiveParticipantRelay,
        participant_id: str,
        participants: list[Participant],
        script: Sequence[HumanScriptStep] = (),
    ):
        """`relay` : le relais du participant ; `script` : les étapes, non
        décroissantes en marqueur.
        """
        script = list(script)
        for previous, current in zip(script, script[1:]):
            if current.at < previous.at:
                raise ValueError(
                    "le script doit être non décroissant en (event_index, boundary) "
                    "(les étapes partent dans l'ordre du script)"
                )
        self._relay = relay
        self._participant_id = participant_id
        self._replica = TranscriptCore(participants)
        self._script = script
        self._received: list[ReplicaOperation] = []
        self._replies: list[Reply] = []
        self._errors: list[ProtocolError] = []
        self._incoming: InOrder = InOrder()
        self._sent: list[ParticipantMessage] = []
        self._awaiting_floor: int | None = None  # n° de la prise de parole en attente

    @property
    def relay(self) -> ReactiveParticipantRelay:
        """Le relais du participant, son seul canal avec le moteur."""
        return self._relay

    @property
    def participant_id(self) -> str:
        return self._participant_id

    @property
    def replica(self) -> TranscriptCore:
        """La copie du transcript du participant : le contenu commité, l'état perçu."""
        return self._replica

    @property
    def received(self) -> list[ReplicaOperation]:
        """Les opérations reçues, dans l'ordre d'application (trace)."""
        return list(self._received)

    @property
    def floors(self) -> int:
        """Nombre de fois où il a eu la parole : ses locutions ouvertes dans
        sa copie (trace)."""
        return sum(
            1
            for operation in self._received
            if operation.kind is ReplicaOperationKind.ADD_LOCUTION
            and operation.data[0] == self._participant_id
        )

    @property
    def sent(self) -> list[ParticipantMessage]:
        """Ses requêtes, numérotées, dans l'ordre d'envoi (trace)."""
        return list(self._sent)

    @property
    def replies(self) -> list[Reply]:
        """Les réponses du moteur à ses requêtes, dans l'ordre (trace)."""
        return list(self._replies)

    @property
    def errors(self) -> list[ProtocolError]:
        """Les erreurs signalées par le moteur (trace)."""
        return list(self._errors)

    @property
    def script_exhausted(self) -> bool:
        """Le script est-il entièrement consommé ?"""
        return not self._script

    def step(self) -> None:
        """Une pompe du relais :

        1) consomme les messages du moteur, dans l'ordre de leurs numéros —
           applique chaque opération à la copie (`apply_to_core`) et la trace,
           garde les réponses et les erreurs ;
        2) émet les étapes du script dont le marqueur est couvert par la copie,
           numérotées, une seule fois chacune, dans l'ordre — un texte
           attendant, après une prise de parole, que la locution du
           participant soit ouverte, ou que la prise de parole soit refusée.
        """
        for message in self._relay.get_engine_messages():
            for ready in self._incoming.push(message.seq, message) or []:
                match ready.type:
                    case EngineMessageType.OPERATION:
                        apply_to_core(self._replica, ready.data)
                        self._received.append(ready.data)
                    case EngineMessageType.REPLY:
                        self._replies.append(ready.data)
                        if (
                            ready.data.request == self._awaiting_floor
                            and ready.data.outcome is Outcome.REJECTED
                        ):
                            self._awaiting_floor = None
                    case EngineMessageType.ERROR:
                        self._errors.append(ready.data)
        if self.has_floor:
            self._awaiting_floor = None
        while self._script and self._covers(self._script[0].at):
            message = self._script[0].message
            if message.type is ParticipantMessageType.LOCUTION and self._awaiting_floor:
                break
            self._script.pop(0)
            self.send(message)

    def send(self, message: ParticipantMessage) -> ParticipantMessage:
        """Envoie une requête au moteur, numérotée ; une prise de parole fait
        attendre les textes qui suivent dans le script, jusqu'à ce que la
        copie montre la locution du participant ouverte ou que la prise de
        parole soit refusée."""
        numbered = replace(message, seq=len(self._sent) + 1)
        self._sent.append(numbered)
        self._relay.put_participant_message(numbered)
        if message.type is ParticipantMessageType.ACTION:
            if message.data.kind is Action.TAKE_FLOOR and not self.has_floor:
                self._awaiting_floor = numbered.seq
        return numbered

    def run(self, stop: threading.Event, poll: float = 0.05) -> None:
        """Pompe le relais au fil des messages du moteur, jusqu'à ce que `stop`
        soit levé — en temps réel, dans un fil à part ; `poll` borne
        l'attente entre deux vérifications de `stop`."""
        self.step()
        while not stop.is_set():
            if self._relay.wait_engine_message(poll):
                self.step()

    @property
    def has_floor(self) -> bool:
        """La copie montre-t-elle la parole au participant : sa locution, la
        dernière, sans fin (conception 4.1) ?"""
        if not len(self._replica):
            return False
        last = self._replica.event(len(self._replica) - 1)
        return (
            last.type is EventType.LOCUTION
            and last.speaker == self._participant_id
            and last.end is None
        )

    def _covers(self, marker: Marker) -> bool:
        """La copie couvre-t-elle le marqueur (voir `HumanScriptStep`) ?"""
        if marker.event_index == -1:
            return True
        if marker.event_index >= len(self._replica):
            return False
        return self._replica.event(marker.event_index).duration_ticks >= marker.boundary
