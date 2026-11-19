"""Participant réactif scripté (phase 2, conception 3.6).

Il tient la place d'un humain derrière son relais, le seul canal avec le
moteur : il applique à sa copie du transcript les opérations reçues
(contenu commité, append-only), compte les `HAS_FLOOR`, et émet les
messages de son script quand sa copie atteint leur marqueur. Comme
l'interface, il attend, après une prise de parole, que sa locution
apparaisse dans sa copie pour envoyer son texte (spec II.1). La phase 3
branchera l'IHM réelle sur le même relais.
"""

import threading
from collections.abc import Sequence
from dataclasses import dataclass

from jidar.protocol import (
    Action,
    EngineMessageType,
    ParticipantMessage,
    ParticipantMessageType,
    ReactiveParticipantRelay,
    ReplicaOperation,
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
        self._floors = 0
        self._awaiting_floor = False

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
        """Nombre de `HAS_FLOOR` reçus (trace)."""
        return self._floors

    @property
    def script_exhausted(self) -> bool:
        """Le script est-il entièrement consommé ?"""
        return not self._script

    def step(self) -> None:
        """Une pompe du relais :

        1) consomme les messages du moteur — compte les `HAS_FLOOR`, applique
           chaque opération à la copie (`apply_to_core`) et la trace ;
        2) émet les étapes du script dont le marqueur est couvert par la copie,
           une seule fois chacune, dans l'ordre — un texte attendant, après
           une prise de parole, que la locution du participant soit ouverte.
        """
        for message in self._relay.get_engine_messages():
            if message.type is EngineMessageType.HAS_FLOOR:
                self._floors += 1
            else:
                operation = message.data
                apply_to_core(self._replica, operation)
                self._received.append(operation)
        if self._has_floor():
            self._awaiting_floor = False
        while self._script and self._covers(self._script[0].at):
            message = self._script[0].message
            if message.type is ParticipantMessageType.LOCUTION and self._awaiting_floor:
                break
            self._relay.put_participant_message(self._script.pop(0).message)
            if message.type is ParticipantMessageType.ACTION:
                if message.data.kind is Action.TAKE_FLOOR and not self._has_floor():
                    self._awaiting_floor = True

    def run(self, stop: threading.Event, poll: float = 0.05) -> None:
        """Pompe le relais au fil des messages du moteur, jusqu'à ce que `stop`
        soit levé — en temps réel, dans un fil à part ; `poll` borne
        l'attente entre deux vérifications de `stop`."""
        self.step()
        while not stop.is_set():
            if self._relay.wait_engine_message(poll):
                self.step()

    def _has_floor(self) -> bool:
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
