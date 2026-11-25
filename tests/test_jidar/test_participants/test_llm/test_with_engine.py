"""Le participant LLM branché sur le moteur, en temps virtuel, avec le double
du service (conception 7)."""

import random

import pytest

from jidar.engine import ApplyToSpeculative, Engine, EngineConfig, UniformArbitration, VirtualPilot
from jidar.inference import FakeInferenceService
from jidar.participants import HumanScriptStep, ScriptedReactiveParticipant
from jidar.participants.llm import LlmParticipant
from jidar.protocol import (
    Action,
    ParticipantAction,
    ParticipantMessage,
    ParticipantMessageType,
    ReactiveParticipantRelay,
)
from jidar.transcript import EventType, Marker, render_view
from test_jidar.test_engine.helpers import PEOPLE, table
from test_jidar.test_engine.test_random_games import WORDS, RandomHuman, replica_view

from .helpers import make_participants
from .test_participant import sheet  # noqa: F401 — fixture


def message(kind, payload):
    return ParticipantMessage(kind, payload)


def test_zorro_answers_alice_after_a_silence(sheet):  # noqa: F811
    people = make_participants()

    def scorer(text, candidates):
        # Zorro prend la parole après une demi-seconde de silence qui suit Alice
        lines = text.split("\n<agir>")[0].split("\n")
        after_alice = lines[-1] == "[Silence 0,5 s]" and lines[-2].startswith("[MJ Alice")
        return {"2": 1.0} if after_alice else {"1": 1.0}

    def generator(text):
        # la suite de la réplique de Zorro après le pré-remplissage
        prefill = text.rsplit("<reponse>\n", 1)[1].rsplit("\n", 1)[-1]
        full = "[Zorro parle] Je frappe à la porte."
        return (full[len(prefill):], True) if full.startswith(prefill) else ("", True)

    service = FakeInferenceService(scorer=scorer, generator=generator)
    zorro = LlmParticipant("zorro", people, service, sheet, "Profil.", rng=random.Random(0))
    alice = ScriptedReactiveParticipant(
        ReactiveParticipantRelay(),
        "alice",
        people,
        [
            HumanScriptStep(Marker(0, 3), message(ParticipantMessageType.ACTION,
                                                  ParticipantAction(Action.TAKE_FLOOR))),
            HumanScriptStep(Marker(0, 3), message(ParticipantMessageType.LOCUTION,
                                                  "Que faites-vous ?")),
            HumanScriptStep(Marker(1, 1), message(ParticipantMessageType.ACTION,
                                                  ParticipantAction(Action.STOP_SPEAKING))),
        ],
    )
    engine = Engine(
        people,
        reactive_ids=["alice", "benjamin"][:1],
        speculative_ids=["zorro"],
        config=EngineConfig(silence_block=10, lot_size=5),
        arbitration=UniformArbitration(0),
    )
    pilot = VirtualPilot(engine, reactive={"alice": alice}, speculative={"zorro": zorro})
    pilot.run(until=8.0)
    view = render_view(alice.replica, "alice")
    assert "[MJ Alice parle] Que faites-vous ?\n[Silence 0,5 s]\n[Zorro parle] Je frappe à la " \
        "porte." in view
    assert all(c.deadline is not None for c in service.calls)
    # N = 4 : « Je frappe à », puis « la porte. » ; le second segment continue
    # la génération du premier, à travers le moteur (conception 7.4)
    first, second = [c.texts[0] for c in service.calls if c.kind == "generate"]
    assert second == first + " Je frappe à la"


def random_llm(participant_id, rng, sheet):  # noqa: F811
    """Le participant LLM (`LlmParticipant`) sur le double déterministe du
    service, sans serveur : le double ne fait presque toujours rien, parfois
    autre chose (un numéro au hasard, possible ou non), et ses segments ont
    quelques mots au hasard."""

    def scorer(text, candidates):
        return {"1": 1.0} if rng.random() < 0.85 else {rng.choice("123456789"): 1.0}

    def generator(text):
        words = "".join(" " + rng.choice(WORDS) for _ in range(rng.randrange(8)))
        return words, rng.random() < 0.3

    service = FakeInferenceService(scorer=scorer, generator=generator)
    return LlmParticipant(participant_id, PEOPLE, service, sheet, "Profil.",
                          rng=random.Random(rng.random()))


def check_thoughts(llm):
    """Les pensées : dans un silence de la copie, dans ses bornes — sauf
    l'avance d'une pensée du silence en cours, générée mais pas encore
    diffusée —, et deux pensées d'un même silence ne se chevauchent pas."""
    by_event = {}
    last = len(llm.replica) - 1
    for thought in llm.thoughts:
        event = llm.replica.event(thought.event_index)
        assert event.type is EventType.SILENCE
        assert 0 < thought.start <= thought.stop
        live = thought.event_index == last and event.end is None
        assert live or thought.stop <= event.duration_ticks
        by_event.setdefault(thought.event_index, []).append(thought)
    for thoughts in by_event.values():
        thoughts.sort(key=lambda t: t.start)
        for first, second in zip(thoughts, thoughts[1:]):
            assert first.closed and first.stop <= second.start


# cinquante parties de 20 secondes, en temps virtuel : quelques secondes
@pytest.mark.parametrize("seed", range(50))
def test_random_games_with_llm_participants(seed, sheet):  # noqa: F811
    rng = random.Random(seed)
    humans = [RandomHuman(pid, random.Random(rng.random()), rate=0.04)
              for pid in ["alice", "benjamin", "charlie"]]
    llms = [random_llm(pid, random.Random(rng.random()), sheet) for pid in ["zorro", "yoko"]]
    latencies = {llm.participant_id: rng.choice([0.0, 0.05, 0.3]) for llm in llms}
    engine, pilot = table(humans, llms, latencies=latencies, seed=seed)
    pilot.run(until=20.0)
    transcript = engine.transcript
    for llm in llms:
        for job in pilot.pending(llm.participant_id):
            if isinstance(job, ApplyToSpeculative):
                llm.apply(job.operation)
        expected = [
            (e.type, e.speaker, e.text, e.duration_ticks, e.end)
            if transcript.projects_to(e, llm.participant_id)
            else None
            for e in transcript.events
        ]
        assert replica_view(llm.replica) == expected
        check_thoughts(llm)
