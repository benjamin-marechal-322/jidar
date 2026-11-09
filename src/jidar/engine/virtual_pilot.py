"""Le pilote en temps virtuel (conception 4.6) : il exécute les ordres du
moteur sur une horloge simulée, sans aucune attente réelle — les déroulés
sont reproductibles, pour les tests et les démos."""

import heapq
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field
from itertools import count

from jidar.participant.reactive import ScriptedReactiveParticipant
from jidar.participant.speculative import SpeculativeParticipant

from .engine import Engine
from .signals import (
    ApplyToSpeculative,
    Ask,
    AskAnswered,
    Cancel,
    Command,
    Generate,
    Input,
    MessagesReceived,
    SegmentGenerated,
    SendToReactive,
    Wait,
    WaitElapsed,
)


@dataclass
class _SpeculativeLane:
    """La file d'un participant spéculatif : ses opérations et ses demandes,
    traitées dans l'ordre, une demande à la fois."""

    participant: SpeculativeParticipant
    latency: float
    jobs: deque[ApplyToSpeculative | Ask | Generate] = field(default_factory=deque)
    busy: bool = False


class VirtualPilot:
    """Exécute les ordres d'un moteur sur une horloge simulée.

    - Les participants réactifs sont des participants scriptés : après chaque
      lot d'ordres, le pilote les fait réagir et rapporte leurs messages au
      moteur, au même instant.
    - Chaque participant spéculatif a sa file : ses opérations sont
      appliquées dans l'ordre, et une demande (`ask`, `generate`) occupe le
      participant pendant sa latence ; sa réponse est rapportée au moteur à
      la fin de cette latence. Une demande annulée qui n'a pas commencé est
      retirée de la file.
    - Une attente de rythme est rapportée au moteur à son échéance.

    `commands` trace les ordres exécutés, datés.
    """

    def __init__(
        self,
        engine: Engine,
        *,
        reactive: Mapping[str, ScriptedReactiveParticipant] | None = None,
        speculative: Mapping[str, SpeculativeParticipant] | None = None,
        latencies: Mapping[str, float] | None = None,
    ):
        latencies = latencies or {}
        self._engine = engine
        self._reactive = dict(reactive or {})
        self._lanes = {
            pid: _SpeculativeLane(participant, latencies.get(pid, 0.0))
            for pid, participant in (speculative or {}).items()
        }
        self._now = 0.0
        self._agenda: list[tuple[float, int, str, Input | None]] = []
        self._sequence = count()
        self.commands: list[tuple[float, Command]] = []

    @property
    def now(self) -> float:
        return self._now

    def run(self, until: float) -> None:
        """Ouvre la partie si besoin, puis déroule les événements jusqu'à
        l'instant `until` compris."""
        if not len(self._engine.transcript):
            self._execute(self._engine.start())
        while self._agenda and self._agenda[0][0] <= until:
            self._now, _, lane, signal = heapq.heappop(self._agenda)
            if lane:
                self._lanes[lane].busy = False
            if signal is not None:
                self._execute(self._engine.handle(signal))
            if lane:
                self._run_lane(lane)
        self._now = max(self._now, until)

    def _schedule(self, delay: float, signal: Input | None, lane: str = "") -> None:
        heapq.heappush(self._agenda, (self._now + delay, next(self._sequence), lane, signal))

    def _execute(self, commands: list[Command]) -> None:
        for command in commands:
            self.commands.append((self._now, command))
            match command:
                case SendToReactive(participant_id, message):
                    self._reactive[participant_id].relay.put_engine_message(message)
                case ApplyToSpeculative(participant_id) | Ask(participant_id=participant_id) | (
                    Generate(participant_id=participant_id)
                ):
                    self._lanes[participant_id].jobs.append(command)
                case Cancel(request_id):
                    self._cancel(request_id)
                case Wait(wait_id, seconds):
                    self._schedule(seconds, WaitElapsed(wait_id))
        for participant_id in self._lanes:
            self._run_lane(participant_id)
        self._pump_reactive()

    def _cancel(self, request_id: int) -> None:
        for lane in self._lanes.values():
            lane.jobs = deque(
                job
                for job in lane.jobs
                if not (isinstance(job, (Ask, Generate)) and job.request_id == request_id)
            )

    def _run_lane(self, participant_id: str) -> None:
        lane = self._lanes[participant_id]
        while lane.jobs and not lane.busy:
            job = lane.jobs.popleft()
            match job:
                case ApplyToSpeculative(_, operation):
                    lane.participant.apply(operation)
                case Ask(request_id, _, event_index, start, end):
                    actions = tuple(lane.participant.ask(event_index, start, end))
                    lane.busy = True
                    self._schedule(lane.latency, AskAnswered(request_id, actions), participant_id)
                case Generate(request_id):
                    segment = lane.participant.generate()
                    lane.busy = True
                    self._schedule(
                        lane.latency, SegmentGenerated(request_id, segment), participant_id
                    )

    def _pump_reactive(self) -> None:
        messages = []
        for participant_id, participant in self._reactive.items():
            participant.step()
            messages.extend(
                (participant_id, message)
                for message in participant.relay.get_participant_messages()
            )
        if messages:
            self._schedule(0.0, MessagesReceived(tuple(messages)))
