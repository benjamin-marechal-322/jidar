"""La reprise d'une partie (conception 4.7) : le moteur démarre avec un
passé — diffusé à chacun tel qu'il le voit —, et la partie continue."""

import random

import pytest

from jidar.engine import (
    ApplyToSpeculative,
    Ask,
    Engine,
    EngineConfig,
    Generate,
    SendToReactive,
    UniformArbitration,
    VirtualPilot,
)
from jidar.protocol import EngineMessageType, Outcome
from jidar.protocol.history import history_operations, rebuild
from jidar.transcript import AnnotationType, EndCause, EventType, Marker, TranscriptCore
from test_jidar.test_engine.helpers import (
    EVERYONE,
    PEOPLE,
    Action,
    act,
    at,
    human,
    llm,
    say,
)
from test_jidar.test_engine.test_random_games import (
    HUMANS,
    LLMS,
    RandomHuman,
    RandomLlm,
    human_view,
    play,
    replica_view,
)
from test_jidar.test_transcript.helpers import add_spoken


def resumed(past, humans=(), llms=(), seed=0, latencies=None, present=None):
    engine = Engine(
        PEOPLE,
        reactive_ids=[h.participant_id for h in humans],
        speculative_ids=[m.participant_id for m in llms],
        config=EngineConfig(silence_block=10, lot_size=5),
        arbitration=UniformArbitration(seed),
        past=past,
        present=present,
    )
    pilot = VirtualPilot(engine, reactive={h.participant_id: h for h in humans},
                         speculative={m.participant_id: m for m in llms}, latencies=latencies)
    return engine, pilot


def past_of(engine):
    """Le passé d'une partie à son présent, ramené à l'instant d'une décision
    — un événement d'aparté au bout part avec ce qui l'a ouvert."""
    past = engine.transcript.core_until(engine.transcript.present)
    past.rewind_to(Marker(len(past) - 1, past.event(len(past) - 1).duration_ticks))
    while past.event(len(past) - 1).type not in (EventType.LOCUTION, EventType.SILENCE):
        previous = len(past) - 2
        past.rewind_to(Marker(previous, past.event(previous).duration_ticks))
    return past


@pytest.mark.parametrize("seed", range(20))
def test_a_random_game_resumed_goes_on_with_the_invariants(seed):
    """Une partie au hasard, reprise à son présent par d'autres participants
    au hasard : chacun reçoit le passé tel qu'il le voit, et la suite garde
    les invariants des parties au hasard."""
    engine, *_ = play(seed, 15.0)
    past = past_of(engine)
    rng = random.Random(seed + 1000)
    humans = [RandomHuman(pid, random.Random(rng.random()), rate=0.04) for pid in HUMANS]
    llms = [RandomLlm(pid, random.Random(rng.random())) for pid in LLMS]
    engine2, pilot = resumed(past, humans, llms, seed,
                             {pid: rng.choice([0.0, 0.05, 0.3]) for pid in LLMS})
    pilot.run(until=12.0)
    transcript = engine2.transcript
    assert transcript.events[: len(past) - 1] == past.events[:-1]
    last = transcript.event(len(past) - 1)
    assert last.text is None or last.text.startswith(past.event(len(past) - 1).text)
    for h in humans:
        pid = h.participant_id
        assert replica_view(h.replica) == human_view(engine2, pid)
        seqs = [c.message.seq for _, c in pilot.commands
                if isinstance(c, SendToReactive) and c.participant_id == pid]
        assert seqs == list(range(1, len(seqs) + 1))
        assert h.errors == []
    for m in llms:
        for job in pilot.pending(m.participant_id):
            if isinstance(job, ApplyToSpeculative):
                m.apply(job.operation)
        assert m.replica.events == rebuild(
            PEOPLE, history_operations(transcript, m.participant_id)).events


def silence_then(speaker, text):
    """Un passé : un silence, puis la locution de `speaker`, en cours."""
    past = TranscriptCore(PEOPLE)
    past.add_silence(9, visibility=EVERYONE)
    past.end_event(EndCause.TAKE_FLOOR, speaker)
    add_spoken(past, speaker, text, visibility=EVERYONE)
    return past


def test_an_llm_speaking_at_the_resumption_goes_on_with_its_locution():
    zorro = llm("zorro", segments=[(" Personne ne répond.", True)])
    engine, _ = resumed(silence_then("zorro", "Je frappe à la porte"), llms=[zorro])
    commands = engine.start()
    replica_ops = [c for c in commands if isinstance(c, ApplyToSpeculative)]
    assert [op.operation.kind.name for op in replica_ops][:2] == ["ADD_SILENCE", "EXTEND_SILENCE"]
    # la dernière frontière n'est pas réglée : le premier lot la couvre, et la
    # suite de la locution attend sa réponse
    end = engine.transcript.event(1).duration_ticks
    (ask,) = [c for c in commands if isinstance(c, Ask)]
    assert (ask.participant_id, ask.event_index, ask.start, ask.end) == ("zorro", 1, end - 1, end)
    assert not any(isinstance(c, Generate) for c in commands)
    engine2, pilot = resumed(silence_then("zorro", "Je frappe à la porte"),
                             llms=[llm("zorro", segments=[(" Personne ne répond.", True)])])
    pilot.run(until=5.0)
    event = engine2.transcript.event(1)
    assert event.text == "Je frappe à la porte Personne ne répond."
    assert event.end.cause is EndCause.STOP_SPEAKING
    assert engine2.transcript.present > Marker(1, 1)


def test_a_human_speaking_at_the_resumption_goes_on_with_its_locution():
    past = silence_then("alice", "Vous arrivez")
    end = past.event(1).duration_ticks
    alice = human("alice", at(1, end, say(" devant l'auberge.")),
                  at(1, end + 2, act(Action.STOP_SPEAKING)))
    engine, pilot = resumed(past, humans=[alice])
    pilot.run(until=5.0)
    event = engine.transcript.event(1)
    assert event.text == "Vous arrivez devant l'auberge."
    assert event.end.cause is EndCause.STOP_SPEAKING
    assert alice.errors == []


def test_a_hand_raised_in_the_past_can_be_lowered():
    """L'état déclaré d'un humain repris est celui du transcript : baisser
    sa main levée est un geste qui change quelque chose."""
    past = TranscriptCore(PEOPLE)
    past.add_silence(5, visibility=EVERYONE)
    past.add_annotation(AnnotationType.HAND_RAISE, "benjamin", EVERYONE)
    past.extend_silence(3)
    benjamin = human("benjamin", at(0, 9, act(Action.LOWER_HAND)))
    engine, pilot = resumed(past, humans=[benjamin, human("alice")])
    pilot.run(until=3.0)
    assert engine.transcript.state.hands_raised == frozenset()
    assert [r.outcome for r in benjamin.replies] == [Outcome.ACCEPTED, Outcome.COMPLETED]
    messages = [c.message for _, c in pilot.commands
                if isinstance(c, SendToReactive) and c.participant_id == "benjamin"]
    assert messages[0].seq == 1 and messages[0].type is EngineMessageType.OPERATION


def test_a_past_must_end_with_a_locution_or_a_silence_in_progress():
    past = silence_then("zorro", "Je frappe.")
    past.end_event(EndCause.STOP_SPEAKING, "zorro")
    engine, _ = resumed(past, llms=[llm("zorro")])
    with pytest.raises(ValueError):
        engine.start()
    engine, _ = resumed(TranscriptCore(PEOPLE), llms=[llm("zorro")])
    with pytest.raises(ValueError):
        engine.start()


def test_the_frontier_of_the_resumption_is_asked_to_the_llms_again():
    """Reprendre à une frontière rejoue ce qui s'y jouait : la main que Zorro
    y levait est retirée, et sa décision à cette frontière, redemandée, la
    relève."""
    past = TranscriptCore(PEOPLE)
    past.add_silence(5, visibility=EVERYONE)
    past.add_annotation(AnnotationType.HAND_RAISE, "zorro", EVERYONE)
    past.rewind_to(Marker(0, 6))
    assert past.state.hands_raised == frozenset()
    zorro = llm("zorro", actions=[(0, 6, Action.RAISE_HAND, {})])
    engine, pilot = resumed(past, humans=[human("alice")], llms=[zorro])
    pilot.run(until=2.0)
    assert engine.transcript.event(0).annotations[5][0].author == "zorro"
    assert engine.transcript.state.hands_raised == frozenset({"zorro"})


def test_the_end_of_the_word_is_future_and_diffused_after_the_present():
    """Un présent au milieu d'un mot : la fin du mot est du futur anticipé —
    un LLM la reçoit, un humain la recevra tick par tick —, et la suite de
    la locution repart après elle."""
    past = silence_then("zorro", "Je frappe à la porte")
    event = past.event(1)
    present = Marker(1, event.duration_ticks - 1)  # avant le dernier tick de « porte »
    alice = human("alice")
    zorro = llm("zorro", segments=[(" Personne ne répond.", True)])
    engine, pilot = resumed(past, humans=[alice], llms=[zorro], present=present)
    commands = engine.start()
    assert engine.transcript.present == present
    sent = [c.message.data for c in commands if isinstance(c, SendToReactive)]
    assert sum(len(op.data[1]) for op in sent if op.kind.name == "EXTEND_LOCUTION") == (
        present.boundary - 1)
    told = [c.operation for c in commands if isinstance(c, ApplyToSpeculative)]
    assert sum(len(op.data[1]) for op in told if op.kind.name == "EXTEND_LOCUTION") == (
        event.duration_ticks - 1)
    alice = human("alice")
    engine2, pilot = resumed(silence_then("zorro", "Je frappe à la porte"), humans=[alice],
                             llms=[llm("zorro", segments=[(" Personne ne répond.", True)])],
                             present=present)
    pilot.run(until=5.0)
    assert engine2.transcript.event(1).text == "Je frappe à la porte Personne ne répond."
    assert alice.replica.event(1).text.startswith("Je frappe à la porte")


def test_a_human_speaking_goes_on_after_the_end_of_the_word():
    """Un humain qui parlait : la fin de son mot est diffusée, et son texte
    suivant se place après elle."""
    past = silence_then("alice", "Vous arrivez")  # V|ous|·arr|iv|ez
    present = Marker(1, past.event(1).duration_ticks - 1)  # avant « ez »
    alice = human("alice", at(1, present.boundary, say(" devant l'auberge.")),
                  at(1, present.boundary + 4, act(Action.STOP_SPEAKING)))
    engine, pilot = resumed(past, humans=[alice], present=present)
    pilot.run(until=5.0)
    assert engine.transcript.event(1).text == "Vous arrivez devant l'auberge."
    assert alice.replica.event(1).text == "Vous arrivez devant l'auberge."
    assert alice.errors == []


def test_a_present_outside_the_last_event_is_refused():
    engine = Engine(PEOPLE, speculative_ids=["zorro"], past=silence_then("zorro", "Bonjour"),
                    present=Marker(0, 3))
    with pytest.raises(ValueError):
        engine.start()
