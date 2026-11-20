"""Les cas rares du moteur (review E3a-6, E3a-9) : génération annulée par une
coupure, parole rendue sans avoir parlé, actions hors de leur lot,
messages et signaux périmés, usage de l'API."""

import logging

import pytest

from jidar.engine import (
    Ask,
    AskAnswered,
    Cancel,
    Engine,
    EngineConfig,
    Generate,
    MessagesReceived,
    SegmentGenerated,
    WaitElapsed,
)
from jidar.engine.engine import _HUMAN_CUTS, _PRIORITY, _InscribedEnd, _Successor
from jidar.protocol import Action, Interruption, LlmSegment, ParticipantMessage
from jidar.transcript import EndCause, EventEnd, EventType, Marker, render_view
from test_jidar.test_engine.helpers import (
    PEOPLE,
    act,
    at,
    human,
    llm,
    say,
    shape,
    table,
)


def test_a_generation_in_progress_is_cancelled_by_a_cut():
    # le moteur piloté à la main : Zorro prend la parole à 4 ; sa génération
    # tarde ; Benjamin le coupe juste après l'ouverture de sa locution — la
    # génération est annulée, et le segment qui arrive ensuite est ignoré
    engine = Engine(PEOPLE, reactive_ids=["benjamin"], speculative_ids=["zorro"])
    commands = engine.start()
    while True:
        asks = [c for c in commands if isinstance(c, Ask)]
        generates = [c for c in commands if isinstance(c, Generate)]
        if generates:
            generate = generates[0]
        actions = []
        for ask in asks:
            if (ask.event_index, ask.start) == (0, 0):
                actions = [Interruption(boundary=4, kind=Action.TAKE_FLOOR)]
            commands = engine.handle(AskAnswered(ask.request_id, actions))
            break
        else:
            if engine.transcript.present >= Marker(1, 1):
                break
            commands = engine.handle(WaitElapsed(engine._wait))
    assert shape(engine.transcript)[1] == ("locution", "zorro", "")
    message = numbered(act(Action.TAKE_FLOOR), 1)
    commands = engine.handle(MessagesReceived((("benjamin", message),)))
    assert Cancel(generate.request_id) in commands
    engine.handle(SegmentGenerated(generate.request_id, LlmSegment("Je réfléchis.", True)))
    assert shape(engine.transcript)[1:3] == [
        ("locution", "zorro", ""),
        ("locution", "benjamin", ""),
    ]
    assert engine.transcript.event(1).end == EventEnd(EndCause.TAKE_FLOOR, "benjamin")


def numbered(message, seq):
    return ParticipantMessage(message.type, message.data, seq)


def test_a_human_takes_the_floor_and_gives_it_back_without_a_word():
    alice = human("alice", at(0, 4, act(Action.TAKE_FLOOR)), at(1, 1, act(Action.STOP_SPEAKING)))
    engine, pilot = table([alice])
    pilot.run(until=1.5)
    assert shape(engine.transcript)[1] == ("locution", "alice", "")
    assert engine.transcript.event(1).end == EventEnd(EndCause.STOP_SPEAKING, "alice")
    assert "[MJ Alice parle] [MJ Alice s'interrompt]" in render_view(alice.replica, "alice")


def test_an_llm_takes_the_floor_and_renounces():
    zorro = llm("zorro", segments=[("", True)], actions=[(0, 4, Action.TAKE_FLOOR, {})])
    engine, pilot = table([human("alice")], [zorro])
    pilot.run(until=1.5)
    assert shape(engine.transcript)[1] == ("locution", "zorro", "")
    assert engine.transcript.event(1).end == EventEnd(EndCause.STOP_SPEAKING, "zorro")
    assert engine.transcript.event(2).type is EventType.SILENCE


def test_an_llm_action_outside_its_lot_is_ignored(caplog):
    # la réponse au lot ]0, 5] propose une action à 8 : défaut du
    # participant, ignoré et journalisé
    zorro = llm("zorro")
    engine, pilot = table([human("alice")], [zorro])
    original = zorro.ask

    def ask(event_index, start, end, request_id=None):
        answer = original(event_index, start, end, request_id)
        if (event_index, start) == (0, 0):
            return [Interruption(boundary=8, kind=Action.RAISE_HAND)]
        return answer

    zorro.ask = ask
    with caplog.at_level(logging.WARNING, logger="jidar.engine.engine"):
        pilot.run(until=1.0)
    assert "hors du lot" in caplog.text
    assert engine.transcript.event(0).annotations == {}


def test_stale_signals_are_ignored(caplog):
    engine = Engine(PEOPLE, reactive_ids=["alice"], config=EngineConfig())
    engine.start()
    # une attente périmée ne débloque rien ; un message d'un inconnu est
    # journalisé
    assert engine.handle(WaitElapsed(999)) == []
    with caplog.at_level(logging.WARNING, logger="jidar.engine.engine"):
        engine.handle(MessagesReceived((("zorro", say("Coucou.")),)))
    assert "non réactif" in caplog.text


def test_the_api_is_used_in_order():
    with pytest.raises(ValueError):
        Engine(PEOPLE, reactive_ids=["alice"], speculative_ids=["alice"])
    with pytest.raises(ValueError):
        Engine(PEOPLE, reactive_ids=["inconnu"])
    engine = Engine(PEOPLE, reactive_ids=["alice"])
    with pytest.raises(RuntimeError):
        engine.handle(WaitElapsed(1))
    engine.start()
    with pytest.raises(RuntimeError):
        engine.start()


def test_every_cut_has_its_end_cause_and_priority():
    # chaque coupure — humaine ou LLM — fixe une fin du même nom (spec I.2)
    for action in (*_HUMAN_CUTS, Action.START_SILENCE):
        assert EndCause(action.value).value == action.value
        assert action in _PRIORITY


def test_reopening_a_human_locution_is_refused():
    # inatteignable par le protocole (une coupure humaine clôt sa frontière) :
    # si l'invariant cassait, le moteur le signalerait au lieu de demander
    # une génération à un humain
    engine = Engine(PEOPLE, reactive_ids=["benjamin"], speculative_ids=["zorro"])
    engine.start()
    end = _InscribedEnd(
        EventEnd(EndCause.TAKE_FLOOR, "benjamin"),
        _Successor(EventType.LOCUTION, speaker="benjamin"),
    )
    with pytest.raises(RuntimeError, match="locution humaine"):
        engine._reopen(end)
