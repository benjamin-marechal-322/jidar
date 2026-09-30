"""Participant réactif (humain) : derrière le relais (A.23, A.24).

Le moteur et le participant (réel ou scripté) n'interagissent que par le
`ReactiveParticipantRelay` (deux queues) : le moteur diffuse le contenu
commité comme `EngineMessage` (miroir des opérations du cœur, append-only
— jamais de troncature, A.23) et le signal `HAS_FLOOR` (« tu as la
parole ») ; le participant émet ses messages (`locution`,
`stop_speaking`, `take_floor`, …) sur la queue opposée, l'initiative aux
interruptions (pas de `ask` — le moteur valide contre son propre état,
I.7).

`ScriptedReactiveParticipant` est la réalisation déterministe de phase 2 :
son script est calé sur des **marqueurs** du transcript (A.19) — une
étape est due quand la réplique du participant couvre le marqueur ; la
phase 3 branchera l'IHM réelle sur le même canal (le relais).
"""

from collections.abc import Sequence
from dataclasses import dataclass

from jidar.participant.operation import (
    ReplicaOperation,
    ReplicaOperationKind,
    apply_to_core,
)
from jidar.transcript import Marker, Participant, TranscriptCore

from ...interface.engine_message import EngineMessageType
from ...interface.participant_message import ParticipantMessage
from ...interface.reactive_participant_relay import ReactiveParticipantRelay


@dataclass(frozen=True)
class HumanScriptStep:
    """Étape du script d'un participant réactif scripté (phase 2) : le
    message à émettre dès que la réplique du participant **couvre** le
    marqueur `at` (A.19, A.23).

    Le participant réagit à ce qu'il a **perçu** : une étape est due si
    `at` est `Marker(-1, 0)` (le départ) et que la réplique est vide, ou
    si l'événement `i` existe dans la réplique avec
    `duration_ticks >= t` — la réplique est dense, un slot SKIP porte une
    durée de 0 : une étape calée à `t > 0` sur un SKIP n'est jamais due
    (exactement comme un tick absolu inatteignable). Une étape jamais due
    n'est jamais émise.

    Le domaine du marqueur est `(-1, 0)` ou `i >= 0, t >= 0` — fail-fast
    au construit (`ValueError`). Le script est non décroissant en
    `(event_index, tick)` (les égalités sont permises : les étapes dues
    au même marqueur partent dans l'ordre du script)."""

    at: Marker
    message: ParticipantMessage

    def __post_init__(self) -> None:
        if self.at.event_index < -1 or self.at.tick < 0:
            raise ValueError(
                "le marqueur est hors du domaine ((-1, 0) ou i >= 0, t >= 0)"
            )
        if self.at.event_index == -1 and self.at.tick != 0:
            raise ValueError("le marqueur du départ est (-1, 0)")


class ScriptedReactiveParticipant:
    """Participant réactif scripté, déterministe (phase 2), derrière le
    relais.

    Le moteur n'interagit qu'avec le relais, le participant n'interagit
    qu'avec le relais (A.23) : la phase 3 branchera l'IHM réelle sur le
    même canal. Sa réplique est un cœur de transcript (A.24) mis à jour
    par les messages moteur du relais — la voie humaine ne reçoit que le
    contenu **commité**, append-only, **jamais de troncature** (A.23) :
    l'absence de troncature est structurelle (l'enum de messages moteur
    n'en porte pas). Les messages sont scriptés sur des marqueurs du
    transcript (A.19) : une étape est émise quand la réplique couvre son
    marqueur, consommée une seule fois, dans l'ordre du script
    (fail-fast au construit : marqueur du domaine, script non
    décroissant)."""

    def __init__(
        self,
        relay: ReactiveParticipantRelay,
        participant_id: str,
        participants: list[Participant],
        script: Sequence[HumanScriptStep] = (),
    ):
        """`relay` : le `ReactiveParticipantRelay` du participant (le
        canal unique moteur ↔ participant, A.23) ; `script` : les étapes
        calées sur des marqueurs du transcript (A.19), non décroissantes
        (fail-fast au construit)."""
        script = list(script)
        for previous, current in zip(script, script[1:]):
            if current.at < previous.at:
                raise ValueError(
                    "le script doit être non décroissant en (event_index, tick) "
                    "(les étapes partent dans l'ordre du script)"
                )
        self._relay = relay
        self._participant_id = participant_id
        self._replica = TranscriptCore(participants)
        self._script = script
        self._received: list[ReplicaOperation] = []
        self._floors = 0

    @property
    def relay(self) -> ReactiveParticipantRelay:
        """Le relais du participant (le canal unique moteur ↔
        participant, A.23)."""
        return self._relay

    @property
    def participant_id(self) -> str:
        return self._participant_id

    @property
    def replica(self) -> TranscriptCore:
        """La réplique du participant (A.24) : un cœur de transcript au
        contenu commité uniquement (A.23), l'état perçu porté par le cœur
        (A.25)."""
        return self._replica

    @property
    def received(self) -> list[ReplicaOperation]:
        """Les opérations reçues (les messages moteur appliqués à la
        réplique), dans l'ordre d'application (trace du protocole,
        A.23)."""
        return list(self._received)

    @property
    def floors(self) -> int:
        """Nombre de signaux `HAS_FLOOR` (« tu as la parole », A.23)
        reçus du moteur (trace du protocole)."""
        return self._floors

    @property
    def script_exhausted(self) -> bool:
        """Le script est-il entièrement consommé (aucune étape à venir) —
        la fin de session côté humain de l'adaptateur temps réel (le
        driver de `RealtimeEngine.run`, A.23)."""
        return not self._script

    def step(self) -> None:
        """Une pompe du relais (A.23) — pumée par le harnais une fois
        avant le premier pas moteur, puis après chaque pas moteur :

        1) consomme les messages moteur du relais : `HAS_FLOOR` est
           compté (`floors`) ; tout autre message est une opération du
           cœur (mêmes noms et payloads que la `ReplicaOperation`
           correspondante) — appliquée à la réplique via
           `apply_to_core`, avec trace dans `received`. Le contrat
           append-only est structurel : l'enum de messages moteur ne
           porte pas de troncature (A.23) ;
        2) émet sur la queue participants du relais les étapes du script
           dont le marqueur est couvert par la réplique — consommées une
           seule fois, dans l'ordre du script."""
        for message in self._relay.get_engine_messages():
            if message.type is EngineMessageType.HAS_FLOOR:
                self._floors += 1
            else:
                operation = ReplicaOperation(
                    ReplicaOperationKind(message.type.value), data=message.data
                )
                apply_to_core(self._replica, operation)
                self._received.append(operation)
        while self._script and self._covers(self._script[0].at):
            self._relay.put_participant_message(self._script.pop(0).message)

    def _covers(self, marker: Marker) -> bool:
        """La réplique couvre-t-elle le marqueur (A.19, A.23) : le
        départ `(-1, 0)` si la réplique est vide ; sinon l'événement
        `i` existe avec `duration_ticks >= t`. La réplique est dense :
        un slot SKIP porte une durée de 0 — une étape calée à `t > 0`
        sur un SKIP n'est jamais due (exactement comme un tick absolu
        inatteignable)."""
        if marker.event_index == -1:
            return len(self._replica) == 0
        if marker.event_index >= len(self._replica):
            return False
        return self._replica.event(marker.event_index).duration_ticks >= marker.tick
