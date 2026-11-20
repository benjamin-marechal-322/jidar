"""Le pilote temps réel (conception 4.6) : de vraies attentes, un fil par
participant. Les scénarios sont courts et les assertions tolèrent la
gigue de l'ordonnanceur."""

import threading
import time

import pytest

from jidar.engine import (
    Ask,
    AskAnswered,
    Engine,
    EngineConfig,
    Generate,
    RealTimePilot,
    UniformArbitration,
    VirtualPilot,
    WaitElapsed,
)
from jidar.engine.realtime_pilot import _SpeculativeWorker, wait_deadline
from jidar.protocol import Interruption, ReactiveParticipantRelay, RequestCancelled
from test_jidar.test_engine.helpers import (
    PEOPLE,
    Action,
    Op,
    act,
    at,
    human,
    llm,
    say,
    shape,
    table,
)


def play_in_real_time(humans, llms, duration):
    """Joue la table en temps réel pendant `duration` secondes ; les humains
    scriptés pompent leur relais dans leurs propres fils."""
    engine = Engine(
        PEOPLE,
        reactive_ids=[h.participant_id for h in humans],
        speculative_ids=[m.participant_id for m in llms],
        config=EngineConfig(),
        arbitration=UniformArbitration(0),
    )
    pilot = RealTimePilot(
        engine,
        relays={h.participant_id: h.relay for h in humans},
        speculative={m.participant_id: m for m in llms},
    )
    stop = threading.Event()
    threads = [threading.Thread(target=h.run, args=(stop,)) for h in humans]
    for thread in threads:
        thread.start()
    try:
        pilot.run(duration)
    finally:
        stop.set()
        for thread in threads:
            thread.join()
    return engine


def greeting_table():
    alice = human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say("Bonjour.")),
        at(1, 4, act(Action.STOP_SPEAKING)),
    )
    zorro = llm(
        "zorro",
        segments=[("Je m'appelle Zorro.", True)],
        actions=[(2, 7, Action.TAKE_FLOOR, {})],
    )
    return alice, zorro


def test_real_time_plays_like_virtual_time():
    alice, zorro = greeting_table()
    engine = play_in_real_time([alice], [zorro], duration=2.5)
    alice_v, zorro_v = greeting_table()
    virtual, pilot = table([alice_v], [zorro_v])
    pilot.run(until=2.5)
    assert shape(engine.transcript)[:4] == shape(virtual.transcript)[:4] == [
        ("silence", 4),
        ("locution", "alice", "Bonjour."),
        ("silence", 7),
        ("locution", "zorro", "Je m'appelle Zorro."),
    ]
    # tout ce qu'Alice a reçu est ce que le présent a dépassé
    received = [op.kind for op in alice.received]
    assert received[:6] == [
        Op.ADD_SILENCE,
        Op.EXTEND_SILENCE,
        Op.EXTEND_SILENCE,
        Op.EXTEND_SILENCE,
        Op.END_EVENT,
        Op.ADD_LOCUTION,
    ]


def test_ticks_follow_the_real_clock():
    alice = human("alice")
    start = time.monotonic()
    engine = play_in_real_time([alice], [], duration=1.0)
    elapsed = time.monotonic() - start
    assert 1.0 <= elapsed < 1.5
    # l'ouverture du silence, sans durée, puis un tick de silence toutes les
    # 0,1 s, sans dérive : une dizaine
    assert 9 <= len(alice.received) <= 12
    assert engine.transcript.present.event_index == 0


def test_stop_ends_the_run_from_another_thread():
    engine = Engine(PEOPLE, reactive_ids=["alice"])
    pilot = RealTimePilot(engine, relays={"alice": human("alice").relay})
    threading.Timer(0.2, pilot.stop).start()
    start = time.monotonic()
    pilot.run()
    assert time.monotonic() - start < 1.0


def test_a_failing_participant_stops_the_pilot():
    # Zorro prend la parole sans rien à dire : son script de segments est vide
    alice, _ = greeting_table()
    zorro = llm("zorro", actions=[(2, 7, Action.TAKE_FLOOR, {})])
    with pytest.raises(ValueError, match="épuisé"):
        play_in_real_time([alice], [zorro], duration=5.0)


class _Gate:
    """Un participant spéculatif dont la première demande bloque jusqu'à
    l'ouverture de la barrière."""

    def __init__(self):
        self.opened = threading.Event()
        self.started = threading.Event()
        self.asks = []

    def apply(self, operation):
        pass

    def ask(self, event_index, start, end, request_id=None):
        self.started.set()
        self.opened.wait()
        self.asks.append((event_index, start, end))
        return [Interruption(boundary=end, kind=Action.RAISE_HAND)]

    def generate(self, request_id=None):
        raise AssertionError("pas de génération dans ce test")


def test_a_cancelled_request_that_has_not_started_is_dropped():
    gate = _Gate()
    reports = []
    worker = _SpeculativeWorker(gate, reports.append)
    worker.start()
    worker.submit(Ask(1, "zorro", 0, 0, 5))
    assert gate.started.wait(1.0)
    worker.submit(Ask(2, "zorro", 0, 5, 10))
    worker.submit(Generate(3, "zorro"))
    worker.cancel(2)
    worker.cancel(3)
    gate.opened.set()
    deadline = time.monotonic() + 1.0
    while not reports and time.monotonic() < deadline:
        time.sleep(0.01)
    worker.stop()
    assert gate.asks == [(0, 0, 5)]
    assert reports == [AskAnswered(1, (Interruption(boundary=5, kind=Action.RAISE_HAND),))]


class _Cancellable(_Gate):
    """Un participant dont la première demande bloque jusqu'à son annulation."""

    def __init__(self):
        super().__init__()
        self.cancelled = threading.Event()

    def ask(self, event_index, start, end, request_id=None):
        if not self.asks:
            self.asks.append((event_index, start, end))
            self.started.set()
            self.cancelled.wait(1.0)
            raise RequestCancelled()
        self.asks.append((event_index, start, end))
        return []

    def cancel(self, request_id):
        self.cancelled.set()


def test_a_cancelled_request_in_progress_is_interrupted_without_answer():
    participant = _Cancellable()
    reports = []
    worker = _SpeculativeWorker(participant, reports.append)
    worker.start()
    worker.submit(Ask(1, "zorro", 0, 0, 5))
    assert participant.started.wait(1.0)
    worker.cancel(2)  # une autre demande : la demande en cours continue
    assert not participant.cancelled.is_set()
    worker.cancel(1)
    assert participant.cancelled.is_set()
    worker.submit(Ask(2, "zorro", 0, 5, 10))
    deadline = time.monotonic() + 1.0
    while not reports and time.monotonic() < deadline:
        time.sleep(0.01)
    worker.stop()
    assert participant.asks == [(0, 0, 5), (0, 5, 10)]
    assert reports == [AskAnswered(2, ())]


class _TimedRelay(ReactiveParticipantRelay):
    """Un relais qui date chaque message du moteur."""

    def __init__(self):
        super().__init__()
        self.times = []

    def put_engine_message(self, engine_message):
        self.times.append(time.monotonic())
        super().put_engine_message(engine_message)


class _StallingEngine(Engine):
    """Un moteur dont le traitement de la 3e fin d'attente prend 0,35 s : le
    pilote prend plus de trois ticks de retard."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._elapsed = 0

    def handle(self, signal):
        if isinstance(signal, WaitElapsed):
            self._elapsed += 1
            if self._elapsed == 3:
                time.sleep(0.35)
        return super().handle(signal)


def test_catching_up_is_bounded_to_one_tick():
    relay = _TimedRelay()
    engine = _StallingEngine(PEOPLE, reactive_ids=["alice"])
    RealTimePilot(engine, relays={"alice": relay}).run(1.0)
    # le tick d'ouverture, sans durée, part avec le premier tick de silence
    ticks = relay.times[1:]
    gaps = [b - a for a, b in zip(ticks, ticks[1:])]
    # le retard n'est pas rattrapé par une rafale de ticks
    assert max(gaps) >= 0.3
    assert min(gaps) >= 0.05


def test_a_wait_is_dated_from_the_previous_deadline_and_catches_up_once():
    # sans dérive : datée de l'échéance précédente, même traitée en retard ;
    # plus d'une attente de retard : elle repart de l'instant présent
    assert wait_deadline(base=10.0, seconds=0.1, now=10.03) == 10.1
    assert wait_deadline(base=10.0, seconds=0.1, now=10.35) == 10.45


class _Hanging(_Cancellable):
    """Un participant dont la première demande bloque jusqu'à son
    annulation, longtemps s'il le faut."""

    def ask(self, event_index, start, end, request_id=None):
        self.started.set()
        self.cancelled.wait(5.0)
        raise RequestCancelled()


@pytest.mark.parametrize("ending", ["durée", "stop"])
def test_the_end_of_the_run_cancels_the_request_in_progress(ending):
    # la partie finit — durée écoulée, ou `stop()` d'un autre fil — pendant
    # que Zorro réfléchit : sa demande est annulée, la partie ne l'attend pas
    zorro = _Hanging()
    engine = Engine(PEOPLE, speculative_ids=["zorro"])
    pilot = RealTimePilot(engine, speculative={"zorro": zorro})
    start = time.monotonic()
    if ending == "stop":
        threading.Timer(0.2, pilot.stop).start()
        pilot.run()
    else:
        pilot.run(0.3)
    assert zorro.cancelled.is_set()
    assert time.monotonic() - start < 1.0


class _FailingEngine(Engine):
    def handle(self, signal):
        if isinstance(signal, WaitElapsed):
            raise ValueError("panne du moteur")
        return super().handle(signal)


def test_an_engine_failure_stops_the_pilot_and_its_threads():
    before = threading.active_count()
    engine = _FailingEngine(PEOPLE, reactive_ids=["alice"], speculative_ids=["zorro"])
    pilot = RealTimePilot(
        engine, relays={"alice": human("alice").relay}, speculative={"zorro": llm("zorro")}
    )
    with pytest.raises(ValueError, match="panne"):
        pilot.run(2.0)
    assert threading.active_count() == before


def test_a_real_time_pilot_runs_once():
    engine = Engine(PEOPLE, reactive_ids=["alice"])
    pilot = RealTimePilot(engine, relays={"alice": human("alice").relay})
    pilot.run(0.1)
    with pytest.raises(RuntimeError, match="qu'une fois"):
        pilot.run(0.1)


@pytest.mark.parametrize("pilot_class", [RealTimePilot, VirtualPilot])
def test_the_pilot_participants_are_those_of_the_engine(pilot_class):
    engine = Engine(PEOPLE, reactive_ids=["alice"], speculative_ids=["zorro"])
    with pytest.raises(ValueError, match=r"réactifs.*manquants \['alice'\]"):
        pilot_class(engine, speculative={"zorro": llm("zorro")})
    with pytest.raises(ValueError, match=r"spéculatifs.*en trop \['yoko'\]"):
        reactive = {"alice": human("alice")}
        if pilot_class is RealTimePilot:
            reactive = {"alice": reactive["alice"].relay}
        keyword = "relays" if pilot_class is RealTimePilot else "reactive"
        pilot_class(engine, **{keyword: reactive},
                    speculative={"zorro": llm("zorro"), "yoko": llm("yoko")})


class _SlowSpeaker:
    """Zorro prend la parole à la frontière 4 du silence d'ouverture, puis
    sa génération bloque jusqu'à son annulation."""

    def __init__(self):
        self.cancelled = threading.Event()

    def apply(self, operation):
        pass

    def ask(self, event_index, start, end, request_id=None):
        if (event_index, start) == (0, 0):
            return [Interruption(boundary=4, kind=Action.TAKE_FLOOR)]
        return []

    def generate(self, request_id=None):
        self.cancelled.wait(5.0)
        raise RequestCancelled()

    def cancel(self, request_id):
        self.cancelled.set()


def test_a_cut_cancels_a_generation_in_progress_through_the_pilot():
    # Benjamin coupe Zorro avant son premier mot : le moteur annule la
    # génération, le pilote interrompt l'appel en cours
    zorro = _SlowSpeaker()
    benjamin = human("benjamin", at(1, 1, act(Action.TAKE_FLOOR)))
    engine = Engine(PEOPLE, reactive_ids=["benjamin"], speculative_ids=["zorro"])
    pilot = RealTimePilot(
        engine, relays={"benjamin": benjamin.relay}, speculative={"zorro": zorro}
    )
    stop = threading.Event()
    pump = threading.Thread(target=benjamin.run, args=(stop,))
    pump.start()
    try:
        pilot.run(1.5)
    finally:
        stop.set()
        pump.join()
    assert zorro.cancelled.is_set()
    assert shape(engine.transcript)[1:3] == [
        ("locution", "zorro", ""),
        ("locution", "benjamin", ""),
    ]
