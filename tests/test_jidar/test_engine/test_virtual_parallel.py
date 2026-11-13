"""Le pilote en temps virtuel en mode parallèle (conception 4.6) : les files
des participants spéculatifs avancent en même temps, et le déroulé reste
celui du mode séquentiel."""

import threading

from jidar.participant.speculative import ScriptedSpeculativeParticipant
from test_jidar.test_engine.helpers import PEOPLE, Action, act, at, human, llm, say, table


def scene(parallel):
    alice = human(
        "alice",
        at(0, 3, act(Action.TAKE_FLOOR)),
        at(0, 3, say("Bonjour !")),
        at(1, 1, say(" Comment allez-vous ?")),
        at(1, 2, act(Action.STOP_SPEAKING)),
    )
    zorro = llm("zorro", segments=[("Je m'appelle Zorro.", True)],
                actions=[(1, 6, Action.RAISE_HAND, {}), (2, 4, Action.TAKE_FLOOR, {})])
    yoko = llm("yoko", actions=[(4, 3, Action.TAKE_FLOOR, {})],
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
