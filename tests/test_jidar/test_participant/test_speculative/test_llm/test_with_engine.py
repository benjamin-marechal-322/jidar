"""Le participant LLM branché sur le moteur, en temps virtuel, avec le double
du service (conception 7)."""

import random

from jidar.engine import Engine, EngineConfig, UniformArbitration, VirtualPilot
from jidar.inference import FakeInferenceService
from jidar.participant import ParticipantAction, ParticipantActionKind
from jidar.participant.reactive import (
    HumanScriptStep,
    ParticipantMessage,
    ParticipantMessageType,
    ReactiveParticipantRelay,
    ScriptedReactiveParticipant,
)
from jidar.participant.speculative.implementations.llm import LlmParticipant
from jidar.transcript import Marker, render_view

from .helpers import make_participants
from .test_participant import sheet  # noqa: F401 — fixture

Action = ParticipantActionKind


def message(kind, payload):
    return ParticipantMessage(kind, payload)


def test_zorro_answers_alice_after_a_silence(sheet):  # noqa: F811
    people = make_participants()

    def scorer(text, candidates):
        # Zorro prend la parole après une demi-seconde de silence qui suit Alice
        lines = text.split("\n<agir>")[0].split("\n")
        after_alice = lines[-1] == "[Silence 0.5 s]" and lines[-2].startswith("[MJ Alice")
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
    assert "[MJ Alice parle] Que faites-vous ?\n[Silence 0.5 s]\n[Zorro parle] Je frappe à la " \
        "porte." in view
    assert all(c.deadline is not None for c in service.calls)
