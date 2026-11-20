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

from jidar.protocol import ReactiveParticipantRelay, RequestCancelled, SpeculativeParticipant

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
    retire de la file si elle n'a pas commencé, et l'interrompt si elle est
    en cours (`cancel` du participant, conception 7.6) : elle n'a alors pas
    de réponse."""

    def __init__(self, participant: SpeculativeParticipant, report: Callable[[_Item], None]):
        self._participant = participant
        self._report = report
        self._jobs: deque[SpeculativeJob] = deque()
        self._condition = threading.Condition()
        self._stopping = False
        self._current: int | None = None  # n° de la demande en cours
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def submit(self, job: SpeculativeJob) -> None:
        with self._condition:
            self._jobs.append(job)
            self._condition.notify()

    def cancel(self, request_id: int) -> None:
        with self._condition:
            self._jobs = without_request(self._jobs, request_id)
            if self._current == request_id:
                self._participant.cancel(request_id)

    def stop(self) -> None:
        """Arrête le fil ; la demande en cours est annulée (conception 7.6),
        pour ne pas faire attendre la fin de la partie."""
        with self._condition:
            self._stopping = True
            if self._current is not None:
                self._participant.cancel(self._current)
            self._condition.notify()
        self._thread.join()

    def _run(self) -> None:
        while True:
            with self._condition:
                self._condition.wait_for(lambda: self._jobs or self._stopping)
                if self._stopping:
                    return
                job = self._jobs.popleft()
                self._current = getattr(job, "request_id", None)
            try:
                answer = run_job(self._participant, job)
            except RequestCancelled:
                answer = None
            except BaseException as error:  # remontée au pilote, qui s'arrête
                self._report(_Failure(error))
                return
            finally:
                with self._condition:
                    self._current = None
            if answer is not None:
                self._report(answer)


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
    est relevée par `run`. À l'arrêt, les demandes en cours sont annulées.
    Un pilote ne joue qu'une fois : `run` ne s'appelle qu'une fois.
    """

    def __init__(
        self,
        engine: Engine,
        *,
        relays: Mapping[str, ReactiveParticipantRelay] | None = None,
        speculative: Mapping[str, SpeculativeParticipant] | None = None,
    ):
        check_participants(engine, relays or {}, speculative or {})
        self._engine = engine
        self._started = False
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
        jusqu'à `stop()`, ou pendant `duration` secondes. Ne s'appelle
        qu'une fois : les demandes encore en file à l'arrêt sont perdues, la
        partie ne pourrait pas reprendre."""
        if self._started:
            raise RuntimeError("un pilote temps réel ne joue qu'une fois")
        self._started = True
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
        self._now = time.monotonic()
        end = None if duration is None else self._now + duration
        if not len(self._engine.transcript):
            self._execute(self._engine.start())
        while True:
            next_timer = self._timers[0][0] if self._timers else None
            deadlines = [d for d in (end, next_timer) if d is not None]
            timeout = max(0.0, min(deadlines) - time.monotonic()) if deadlines else None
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
                    self._now = time.monotonic()
                    self._execute(self._engine.handle(item))
            while self._timers and self._timers[0][0] <= time.monotonic():
                self._now, wait_id = heapq.heappop(self._timers)
                self._execute(self._engine.handle(WaitElapsed(wait_id)))
            if end is not None and time.monotonic() >= end:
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
                    deadline = wait_deadline(self._now, seconds, time.monotonic())
                    heapq.heappush(self._timers, (deadline, wait_id))


def wait_deadline(base: float, seconds: float, now: float) -> float:
    """L'échéance d'une attente de rythme (conception 4.6) : datée de `base`
    — l'échéance de l'attente précédente, ou l'instant du traitement —, sans
    dérive ; si elle est déjà passée à `now` — plus d'une attente de retard
    —, elle repart de `now`, sans rafale pour rattraper l'horloge."""
    deadline = base + seconds
    return deadline if deadline > now else now + seconds

