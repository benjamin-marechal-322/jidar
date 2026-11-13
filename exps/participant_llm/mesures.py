"""Mesure les temps des participants LLM en temps réel, sur la scène de la démo
(`demos/demo_llm.py`) : durée des demandes `ask` et `generate`, et surtout
l'attente d'un `ask` dans la file de son participant — en particulier derrière
la génération du même participant, puisqu'un participant ne traite qu'un appel
à la fois (conception 4.6).

Le serveur doit tourner (Gemma, `doc/serveurs.md`). Usage :
`python exps/participant_llm/mesures.py [--duree 60] [--graine 3]` (depuis la
racine du dépôt, ou par le relais).
"""

import argparse
import random
import statistics
import sys
import threading
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "demos")]

import demo_llm  # noqa: E402

from jidar.engine import (  # noqa: E402
    Engine,
    EngineConfig,
    RealTimePilot,
    UniformArbitration,
    realtime_pilot,  # noqa: E402
)
from jidar.engine.signals import Ask, Generate  # noqa: E402
from jidar.inference import SGLangService  # noqa: E402
from jidar.participant.reactive import (  # noqa: E402
    HumanScriptStep,
    ReactiveParticipantRelay,
    ScriptedReactiveParticipant,
)
from jidar.participant.speculative import RequestCancelled  # noqa: E402
from jidar.participant.speculative.implementations.llm import (  # noqa: E402
    DATA_DIR,
    LlmParticipant,
    ModelSheet,
    profile_text,
)
from jidar.transcript import Marker  # noqa: E402

LOCK = threading.Lock()
SUBMITTED: dict[tuple, list[float]] = defaultdict(list)  # clé de demande -> instants d'envoi
CALLS: list[dict] = []  # un appel terminé : participant, espèce, clé, envoi, début, fin, issue


def key_of(job) -> tuple | None:
    match job:
        case Ask(_, pid, event_index, start, end):
            return (pid, "ask", (event_index, start, end))
        case Generate(_, pid):
            return (pid, "generate", None)
    return None


_submit = realtime_pilot._SpeculativeWorker.submit


def submit(self, job) -> None:
    key = key_of(job)
    if key is not None:
        with LOCK:
            SUBMITTED[key].append(time.monotonic())
    _submit(self, job)


realtime_pilot._SpeculativeWorker.submit = submit


class Timed:
    """Un participant LLM dont chaque appel est daté."""

    def __init__(self, inner: LlmParticipant):
        self.inner = inner
        self.participant_id = inner.participant_id

    def apply(self, operation) -> None:
        self.inner.apply(operation)

    def cancel(self, request_id) -> None:
        self.inner.cancel(request_id)

    def _timed(self, kind, detail, call):
        key = (self.participant_id, kind, detail)
        start = time.monotonic()
        with LOCK:
            sent = SUBMITTED[key].pop(0) if SUBMITTED[key] else start
        outcome = "ok"
        try:
            return call()
        except RequestCancelled:
            outcome = "annulée"
            raise
        finally:
            with LOCK:
                CALLS.append({"pid": self.participant_id, "kind": kind, "detail": detail,
                              "sent": sent, "start": start, "end": time.monotonic(),
                              "outcome": outcome})

    def ask(self, event_index, start, end, request_id=None):
        return self._timed("ask", (event_index, start, end),
                           lambda: self.inner.ask(event_index, start, end, request_id))

    def generate(self, request_id=None):
        return self._timed("generate", None, lambda: self.inner.generate(request_id))


def summary(values: list[float]) -> str:
    if not values:
        return "—"
    values = sorted(values)
    p90 = values[min(len(values) - 1, int(0.9 * len(values)))]
    return (f"médiane {statistics.median(values) * 1000:.0f} ms, 90 % {p90 * 1000:.0f} ms, "
            f"max {values[-1] * 1000:.0f} ms ({len(values)})")


def overlap(a0, a1, b0, b1) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://localhost:30000")
    parser.add_argument("--duree", type=float, default=60.0)
    parser.add_argument("--graine", type=int, default=3)
    args = parser.parse_args()

    sheet = ModelSheet.load(DATA_DIR / "modeles" / "gemma-4-26b-a4b.toml")
    service = SGLangService(args.url)
    demo_llm.check_server(service, sheet)
    rng = random.Random(args.graine)
    llms = {
        pid: Timed(LlmParticipant(pid, demo_llm.PEOPLE, service, sheet, profile_text(name),
                                  rng=random.Random(rng.random())))
        for pid, name in (("yoko", "Yoko"), ("zorro", "Zorro"))
    }
    alice = ScriptedReactiveParticipant(
        ReactiveParticipantRelay(), "alice", demo_llm.PEOPLE,
        [HumanScriptStep(Marker(0, 3), demo_llm.act(demo_llm.Action.TAKE_FLOOR)),
         HumanScriptStep(Marker(0, 3), demo_llm.say(demo_llm.OPENING)),
         HumanScriptStep(Marker(1, 1), demo_llm.act(demo_llm.Action.STOP_SPEAKING))],
    )
    engine = Engine(demo_llm.PEOPLE, reactive_ids=["alice"], speculative_ids=list(llms),
                    config=EngineConfig(silence_block=10, lot_size=5),
                    arbitration=UniformArbitration(args.graine))
    pilot = RealTimePilot(engine, relays={"alice": alice.relay}, speculative=llms)
    stop = threading.Event()
    pump = threading.Thread(target=alice.run, args=(stop,))
    pump.start()
    try:
        pilot.run(args.duree)
    finally:
        stop.set()
        pump.join()

    print("\n=== Temps des appels ===")
    for pid in llms:
        mine = [c for c in CALLS if c["pid"] == pid]
        asks = [c for c in mine if c["kind"] == "ask" and c["outcome"] == "ok"]
        gens = [c for c in mine if c["kind"] == "generate" and c["outcome"] == "ok"]
        cancelled = [c for c in mine if c["outcome"] != "ok"]
        own_speech = [c for c in asks
                      if any(g["start"] <= c["sent"] < g["end"] for g in gens)]
        behind_gen = [sum(overlap(c["sent"], c["start"], g["start"], g["end"]) for g in gens)
                      for c in asks]
        print(f"\n{pid.capitalize()} : {len(asks)} ask, {len(gens)} generate, "
              f"{len(cancelled)} annulés en cours")
        print(f"  ask, durée              : {summary([c['end'] - c['start'] for c in asks])}")
        print(f"  ask, attente en file    : {summary([c['start'] - c['sent'] for c in asks])}")
        print(f"  ask posés pendant une génération du même participant : {len(own_speech)}")
        print("  ask, attente derrière une génération : "
              f"{summary([w for w in behind_gen if w > 0])}")
        print(f"  generate, durée         : {summary([c['end'] - c['start'] for c in gens])}")
        print(f"  generate, attente       : {summary([c['start'] - c['sent'] for c in gens])}")
    origin = min(c["sent"] for c in CALLS) if CALLS else 0.0
    print("\nAppels les plus lents (instant d'envoi depuis le premier appel) :")
    for c in sorted(CALLS, key=lambda c: c["start"] - c["end"])[:6]:
        print(f"  {c['pid']} {c['kind']} {c['detail'] or ''} : envoyé à "
              f"{c['sent'] - origin:.1f} s, durée {(c['end'] - c['start']) * 1000:.0f} ms "
              f"({c['outcome']})")
    lots = defaultdict(list)
    for c in CALLS:
        if c["kind"] == "ask" and c["outcome"] == "ok":
            lots[c["detail"]].append(c)
    latency = [max(c["end"] for c in cs) - min(c["sent"] for c in cs) for cs in lots.values()]
    print(f"\nLots : réponse du dernier participant, depuis l'envoi : {summary(latency)}")
    print(f"  lots au-delà de 0,5 s : {sum(1 for x in latency if x > 0.5)} sur {len(latency)}")
    print("\n=== Vue d'Alice ===\n")
    print(demo_llm.render_view(alice.replica, "alice"))


if __name__ == "__main__":
    main()
