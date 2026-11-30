"""Le pilote en temps virtuel en mode parallèle (conception 4.6) : les files
des participants spéculatifs avancent en même temps, et le déroulé reste
celui du mode séquentiel."""

import threading

from jidar.participants import ScriptedSpeculativeParticipant
from test_jidar.test_engine.helpers import PEOPLE, Action, act, at, human, llm, say, table


def scene(parallel):
    alice = human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say("Bonjour !")),
        at(1, 2, say(" Comment allez-vous ?")),
        at(1, 3, act(Action.STOP_SPEAKING)),
    )
    zorro = llm("zorro", segments=[("Je m'appelle Zorro.", True)],
                actions=[(1, 7, Action.RAISE_HAND, {}), (2, 5, Action.TAKE_FLOOR, {})])
    yoko = llm("yoko", actions=[(4, 4, Action.TAKE_FLOOR, {})],
               segments=[("Enchantée, moi c'est Yoko.", True)])
    engine, pilot = table([alice], [zorro, yoko], latencies={"zorro": 0.3}, parallel=parallel)
    pilot.run(until=6.0)
    return pilot


def test_parallel_and_sequential_runs_are_identical():
    sequential, parallel = scene(False), scene(True)
    assert [repr(entry) for entry in parallel.log] == [repr(e) for e in sequential.log]


class _Rendezvous(ScriptedSpeculativeParticipant):
    """Un participant dont la première demande attend que l'autre participant
    soit lui aussi dans sa demande : impossible en mode séquentiel."""

    def __init__(self, participant_id, barrier):
        super().__init__(participant_id, PEOPLE)
        self._barrier = barrier
        self.met = False

    def ask(self, event_index, start, end, request_id=None):
        if not self.met:
            self._barrier.wait(timeout=2)
            self.met = True
        return super().ask(event_index, start, end, request_id)


def test_parallel_lanes_run_at_the_same_time():
    barrier = threading.Barrier(2)
    zorro, yoko = _Rendezvous("zorro", barrier), _Rendezvous("yoko", barrier)
    engine, pilot = table([], [zorro, yoko], parallel=True)
    pilot.run(until=1.0)
    assert zorro.met and yoko.met


def test_a_stop_check_ends_the_run_early_and_keeps_the_clock_at_the_last_event():
    """Une borne en temps réel (`stop`) arrête le déroulé avant `until` : rien
    après le dernier événement traité, et la suite reprend où il s'est
    arrêté — le même déroulé, en deux fois."""
    whole = scene(False)
    calls = []

    def stop():
        calls.append(None)
        return len(calls) > 40

    alice = human("alice", at(0, 4, act(Action.TAKE_FLOOR)), at(0, 4, say("Bonjour !")),
                  at(1, 2, say(" Comment allez-vous ?")), at(1, 3, act(Action.STOP_SPEAKING)))
    zorro = llm("zorro", segments=[("Je m'appelle Zorro.", True)],
                actions=[(1, 7, Action.RAISE_HAND, {}), (2, 5, Action.TAKE_FLOOR, {})])
    yoko = llm("yoko", actions=[(4, 4, Action.TAKE_FLOOR, {})],
               segments=[("Enchantée, moi c'est Yoko.", True)])
    engine, pilot = table([alice], [zorro, yoko], latencies={"zorro": 0.3})
    assert pilot.run(until=6.0, stop=stop) is False
    stopped_at = pilot.now
    assert 0 < stopped_at < 6.0 and len(pilot.log) < len(whole.log)
    assert all(when <= stopped_at for when, _ in pilot.log)
    assert pilot.run(until=6.0) is True and pilot.now == 6.0
    assert [repr(entry) for entry in pilot.log] == [repr(e) for e in whole.log]


def test_a_stop_in_parallel_mode_leaves_no_lane_busy_and_resumes_identically():
    """En mode parallèle (celui de la table LLM), l'arrêt tombe entre deux
    instants : toutes les files sont vides, comme à la fin d'un pas, et la
    suite redonne le même déroulé."""
    whole = scene(True)
    for limit in (5, 20, 60):
        calls = []

        def stop(limit=limit):
            calls.append(None)
            return len(calls) > limit

        alice = human("alice", at(0, 4, act(Action.TAKE_FLOOR)), at(0, 4, say("Bonjour !")),
                      at(1, 2, say(" Comment allez-vous ?")),
                      at(1, 3, act(Action.STOP_SPEAKING)))
        zorro = llm("zorro", segments=[("Je m'appelle Zorro.", True)],
                    actions=[(1, 7, Action.RAISE_HAND, {}), (2, 5, Action.TAKE_FLOOR, {})])
        yoko = llm("yoko", actions=[(4, 4, Action.TAKE_FLOOR, {})],
                   segments=[("Enchantée, moi c'est Yoko.", True)])
        engine, pilot = table([alice], [zorro, yoko], latencies={"zorro": 0.3}, parallel=True)
        assert pilot.run(until=6.0, stop=stop) is False
        assert all(when <= pilot.now for when, _ in pilot.log)
        assert not any(when == pilot.now for when, *_ in pilot._agenda)  # instant fini
        assert pilot.run(until=6.0) is True
        assert [repr(entry) for entry in pilot.log] == [repr(e) for e in whole.log]
