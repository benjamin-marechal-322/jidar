"""Le pilote temps réel (conception 4.6) : il exécute les ordres du moteur
avec des attentes réelles. C'est la couche d'asynchronisme du moteur — les
méthodes des participants restent synchrones (conception 3.5)."""

import heapq
import queue
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from jidar.participant.reactive import ReactiveParticipantRelay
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

#: Délai entre deux vérifications de l'arrêt, dans les fils qui attendent.
_POLL = 0.05


@dataclass(frozen=True)
class _Failure:
    """Une exception levée dans un fil de participant, remontée au pilote."""

    error: BaseException


class _Stop:
    """Le signal d'arrêt du pilote."""


_Item = Input | _Failure | _Stop


class _SpeculativeWorker:
    """Le fil d'un participant spéculatif : sa file d'opérations et de
    demandes, traitée dans l'ordre — la copie du participant est ainsi
    toujours à jour quand une demande lui est posée. Annuler une demande la
    retire de la file si elle n'a pas commencé."""

    def __init__(self, participant: SpeculativeParticipant, report: Callable[[_Item], None]):
        self._participant = participant
        self._report = report
        self._jobs: deque[ApplyToSpeculative | Ask | Generate] = deque()
        self._condition = threading.Condition()
        self._stopping = False
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def submit(self, job: ApplyToSpeculative | Ask | Generate) -> None:
        with self._condition:
            self._jobs.append(job)
            self._condition.notify()

    def cancel(self, request_id: int) -> None:
        with self._condition:
            self._jobs = deque(
                job
                for job in self._jobs
                if not (isinstance(job, (Ask, Generate)) and job.request_id == request_id)
            )

    def stop(self) -> None:
        with self._condition:
            self._stopping = True
            self._condition.notify()
        self._thread.join()

    def _run(self) -> None:
        while True:
            with self._condition:
                self._condition.wait_for(lambda: self._jobs or self._stopping)
                if self._stopping:
                    return
                job = self._jobs.popleft()
            try:
                result = self._execute(job)
            except BaseException as error:  # remontée au pilote, qui s'arrête
                self._report(_Failure(error))
                return
            if result is not None:
                self._report(result)

    def _execute(self, job: ApplyToSpeculative | Ask | Generate) -> Input | None:
        match job:
            case ApplyToSpeculative(_, operation):
                self._participant.apply(operation)
                return None
            case Ask(request_id, _, event_index, start, end):
                actions = self._participant.ask(event_index, start, end)
                return AskAnswered(request_id, tuple(actions))
            case Generate(request_id):
                return SegmentGenerated(request_id, self._participant.generate())


class _RelayReader:
    """Le fil lecteur d'un relais réactif : il rapporte au pilote les
    messages du participant, par lots."""

    def __init__(
        self,
        participant_id: str,
        relay: ReactiveParticipantRelay,
        report: Callable[[_Item], None],
    ):
        self._participant_id = participant_id
        self._relay = relay
        self._report = report
        self._stopping = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stopping.set()
        self._thread.join()

    def _run(self) -> None:
        while not self._stopping.is_set():
            if not self._relay.wait_participant_message(_POLL):
                continue
            messages = self._relay.get_participant_messages()
            if messages:
                batch = tuple((self._participant_id, message) for message in messages)
                self._report(MessagesReceived(batch))


class RealTimePilot:
    """Exécute les ordres d'un moteur en temps réel.

    Le moteur n'est touché que par le fil qui appelle `run` : les fils des
    participants spéculatifs et les lecteurs des relais lui rapportent leurs
    réponses et leurs messages par une file.

    Une attente de rythme est datée de l'échéance de l'attente précédente,
    non de son traitement : un léger retard du pilote ne s'accumule pas sur
    la diffusion. Le rattrapage est borné : une attente dont l'échéance est
    déjà passée quand elle est programmée — le pilote a pris plus d'une
    durée de tick de retard — repart de l'instant présent, sans rafale de
    ticks pour rattraper l'horloge.

    Une exception levée par un participant spéculatif arrête le pilote et
    est relevée par `run`.
    """

    def __init__(
        self,
        engine: Engine,
        *,
        relays: Mapping[str, ReactiveParticipantRelay] | None = None,
        speculative: Mapping[str, SpeculativeParticipant] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._engine = engine
        self._clock = clock
        self._inbox: queue.Queue[_Item] = queue.Queue()
        self._relays = dict(relays or {})
        self._workers = {
            pid: _SpeculativeWorker(participant, self._inbox.put)
            for pid, participant in (speculative or {}).items()
        }
        self._readers = [
            _RelayReader(pid, relay, self._inbox.put) for pid, relay in self._relays.items()
        ]
        self._timers: list[tuple[float, int]] = []  # (échéance, n° d'attente)
        self._now = 0.0

    def stop(self) -> None:
        """Demande l'arrêt du pilote ; utilisable depuis n'importe quel fil."""
        self._inbox.put(_Stop())

    def run(self, duration: float | None = None) -> None:
        """Ouvre la partie si besoin, puis exécute les ordres du moteur
        jusqu'à `stop()`, ou pendant `duration` secondes."""
        for worker in self._workers.values():
            worker.start()
        for reader in self._readers:
            reader.start()
        try:
            self._loop(duration)
        finally:
            for reader in self._readers:
                reader.stop()
            for worker in self._workers.values():
                worker.stop()

    def _loop(self, duration: float | None) -> None:
        self._now = self._clock()
        end = None if duration is None else self._now + duration
        if not len(self._engine.transcript):
            self._execute(self._engine.start())
        while True:
            next_timer = self._timers[0][0] if self._timers else None
            deadlines = [d for d in (end, next_timer) if d is not None]
            timeout = max(0.0, min(deadlines) - self._clock()) if deadlines else None
            try:
                item = self._inbox.get(timeout=timeout)
            except queue.Empty:
                item = None
            match item:
                case _Stop():
                    return
                case _Failure(error):
                    raise error
                case None:
                    pass
                case _:
                    self._now = self._clock()
                    self._execute(self._engine.handle(item))
            while self._timers and self._timers[0][0] <= self._clock():
                self._now, wait_id = heapq.heappop(self._timers)
                self._execute(self._engine.handle(WaitElapsed(wait_id)))
            if end is not None and self._clock() >= end:
                return

    def _execute(self, commands: list[Command]) -> None:
        for command in commands:
            match command:
                case SendToReactive(participant_id, message):
                    self._relays[participant_id].put_engine_message(message)
                case (
                    ApplyToSpeculative(participant_id=participant_id)
                    | Ask(participant_id=participant_id)
                    | Generate(participant_id=participant_id)
                ):
                    self._workers[participant_id].submit(command)
                case Cancel(request_id):
                    for worker in self._workers.values():
                        worker.cancel(request_id)
                case Wait(wait_id, seconds):
                    deadline = self._now + seconds
                    if deadline <= self._clock():  # plus d'un tick de retard
                        deadline = self._clock() + seconds
                    heapq.heappush(self._timers, (deadline, wait_id))
