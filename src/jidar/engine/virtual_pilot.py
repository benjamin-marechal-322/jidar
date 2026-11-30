"""Le pilote en temps virtuel (conception 4.6) : il exécute les ordres du
moteur sur une horloge simulée, sans aucune attente réelle — les déroulés
sont reproductibles, pour les tests et les démos."""

import heapq
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from itertools import count

from jidar.participants import ScriptedReactiveParticipant
from jidar.protocol import ParticipantMessage, SpeculativeParticipant

from .engine import Engine
from .jobs import SpeculativeJob, check_participants, run_job, without_request
from .signals import (
    ApplyToSpeculative,
    Ask,
    Cancel,
    Command,
    Generate,
    Input,
    MessagesReceived,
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
    jobs: deque[SpeculativeJob] = field(default_factory=deque)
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

    `commands` trace les ordres exécutés, datés ; `log`, les événements
    rapportés au moteur et les ordres exécutés, dans l'ordre où ils ont eu
    lieu.

    `parallel` : les files des participants spéculatifs sont traitées en
    même temps, chacune dans son fil, puis les réponses sont rapportées dans
    l'ordre des files — exactement le déroulé du mode séquentiel, pourvu que
    les participants ne partagent pas d'état modifiable (un cache, un
    générateur aléatoire commun) ; plus vite quand ils attendent un serveur
    (de vrais LLM). Le temps de
    calcul ne compte pas dans le temps virtuel : la partie avance au plus vite
    (régime sans humain, `doc/service-llm.md`, § 6).
    """

    def __init__(
        self,
        engine: Engine,
        *,
        reactive: Mapping[str, ScriptedReactiveParticipant] | None = None,
        speculative: Mapping[str, SpeculativeParticipant] | None = None,
        latencies: Mapping[str, float] | None = None,
        parallel: bool = False,
    ):
        check_participants(engine, reactive or {}, speculative or {})
        latencies = latencies or {}
        self._parallel = parallel
        self._engine = engine
        self._reactive = dict(reactive or {})
        self._lanes = {
            pid: _SpeculativeLane(participant, latencies.get(pid, 0.0))
            for pid, participant in (speculative or {}).items()
        }
        self._now = 0.0
        self._agenda: list[tuple[float, int, str, Input]] = []
        self._sequence = count()
        self.commands: list[tuple[float, Command]] = []
        self.log: list[tuple[float, Input | Command]] = []

    @property
    def now(self) -> float:
        return self._now

    def run(self, until: float, stop: Callable[[], bool] | None = None) -> bool:
        """Ouvre la partie si besoin, puis déroule les événements jusqu'à
        l'instant `until` compris. `stop`, consulté avant chaque nouvel
        instant, arrête le déroulé plus tôt (une borne en temps réel, par
        exemple) : tous les événements de l'instant en cours sont traités —
        réponses remises, opérations appliquées, comme à la fin d'un `run` —,
        l'horloge reste à cet instant, et `run` rend False ; True s'il est
        allé jusqu'à `until`."""
        if not len(self._engine.transcript):
            self._execute(self._engine.start())
        while self._agenda and self._agenda[0][0] <= until:
            if stop is not None and self._agenda[0][0] > self._now and stop():
                return False
            self._now, _, lane, signal = heapq.heappop(self._agenda)
            if lane:
                self._lanes[lane].busy = False  # la file avance après `handle`
            self.log.append((self._now, signal))
            self._execute(self._engine.handle(signal))
        self._now = max(self._now, until)
        return True

    def deliver(self, messages: Sequence[tuple[str, ParticipantMessage]]) -> None:
        """Remet au moteur, à l'instant courant, des messages de participants
        réactifs — dans un ordre choisi par un test, par exemple."""
        self._schedule(0.0, MessagesReceived(tuple(messages)))

    def pending(self, participant_id: str) -> list[SpeculativeJob]:
        """Les ordres encore en file d'un participant spéculatif, que sa
        copie n'a pas encore reçus."""
        return list(self._lanes[participant_id].jobs)

    def _schedule(self, delay: float, signal: Input, lane: str = "") -> None:
        heapq.heappush(self._agenda, (self._now + delay, next(self._sequence), lane, signal))

    def _execute(self, commands: list[Command]) -> None:
        for command in commands:
            self.commands.append((self._now, command))
            self.log.append((self._now, command))
            match command:
                case SendToReactive(participant_id, message):
                    self._reactive[participant_id].relay.put_engine_message(message)
                case (
                    ApplyToSpeculative(participant_id=participant_id)
                    | Ask(participant_id=participant_id)
                    | Generate(participant_id=participant_id)
                ):
                    self._lanes[participant_id].jobs.append(command)
                case Cancel(request_id):
                    self._cancel(request_id)
                case Wait(wait_id, seconds):
                    self._schedule(seconds, WaitElapsed(wait_id))
        self._run_lanes(list(self._lanes))
        self._pump_reactive()

    def _cancel(self, request_id: int) -> None:
        for lane in self._lanes.values():
            lane.jobs = without_request(lane.jobs, request_id)

    def _run_lanes(self, participant_ids: list[str]) -> None:
        """Traite les files : dans chacune, les opérations puis la première
        demande, qui occupe le participant le temps de sa latence. En mode
        parallèle, les files avancent en même temps ; les réponses sont
        programmées ensuite, dans l'ordre des files, comme en séquentiel."""
        ready = [pid for pid in participant_ids if self._lanes[pid].jobs
                 and not self._lanes[pid].busy]
        if self._parallel and len(ready) > 1:
            with ThreadPoolExecutor(max_workers=len(ready)) as pool:
                answers = list(pool.map(self._advance_lane, ready))
        else:
            answers = [self._advance_lane(pid) for pid in ready]
        for participant_id, answer in zip(ready, answers):
            if answer is not None:
                self._schedule(self._lanes[participant_id].latency, answer, participant_id)

    def _advance_lane(self, participant_id: str) -> Input | None:
        """Exécute les ordres de la file jusqu'à la première demande, qui rend
        le participant occupé ; renvoie sa réponse (rien si la file s'épuise)."""
        lane = self._lanes[participant_id]
        while lane.jobs and not lane.busy:
            answer = run_job(lane.participant, lane.jobs.popleft())
            if answer is not None:
                lane.busy = True
                return answer
        return None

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
