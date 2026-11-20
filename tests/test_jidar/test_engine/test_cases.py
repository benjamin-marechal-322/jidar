"""Les cas de comportement du moteur (doc/moteur-cas.md), joués en temps
virtuel avec des participants scriptés (X = 10, M = 5) ; le cas 12, avec
le moteur piloté à la main."""

import pytest

from jidar.engine import (
    Ask,
    AskAnswered,
    Cancel,
    Engine,
    Generate,
    MessagesReceived,
    SegmentGenerated,
    SendToReactive,
    Wait,
    WaitElapsed,
)
from jidar.protocol import (
    CompletionResult,
    EngineMessageType,
    Interruption,
    LlmSegment,
    Outcome,
    ParticipantMessage,
    TextTicks,
)
from jidar.transcript import AnnotationType, EndCause, EventEnd, EventType, Marker, render_view
from test_jidar.test_engine.helpers import (
    EVERYONE,
    PEOPLE,
    Action,
    Op,
    act,
    annotations,
    at,
    human,
    kinds,
    llm,
    outcomes,
    say,
    shape,
    table,
)

ZORRO_TEXT = "Je m'appelle Zorro, je suis un LLM."


def test_case_1_no_participant_the_silence_extends_forever():
    engine, pilot = table()
    pilot.run(until=2.95)
    transcript = engine.transcript
    assert [event.type for event in transcript.events] == [EventType.SILENCE]
    # un tick de silence diffusé par période de 0,1 s
    assert transcript.present == Marker(0, 31)
    # l'anticipation garde quelques blocs d'avance, sans rien envoyer
    assert engine.anticipation >= transcript.present
    assert transcript.event(0).duration_ticks >= 30
    assert {type(command) for _, command in pilot.commands} == {Wait}


def alice_says_hello(stop_at: Marker = Marker(1, 4)):
    return human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say("Bonjour.")),
        at(stop_at.event_index, stop_at.boundary, act(Action.STOP_SPEAKING)),
    )


def test_case_2_a_single_reactive_participant():
    alice = alice_says_hello()
    engine, pilot = table([alice])
    pilot.run(until=1.0)
    transcript = engine.transcript
    assert shape(transcript)[:2] == [("silence", 4), ("locution", "alice", "Bonjour.")]
    assert transcript.event(2).type is EventType.SILENCE
    assert alice.floors == 1
    # diffusion tick par tick, le présent avançant avant chaque envoi ; la
    # fin de chaque événement suit son dernier tick (spec I.2)
    received = [(op.kind, op.data) for op in alice.received[:10]]
    assert received == [
        (Op.ADD_SILENCE, (0, EVERYONE)),
        (Op.EXTEND_SILENCE, (1,)),
        (Op.EXTEND_SILENCE, (1,)),
        (Op.EXTEND_SILENCE, (1,)),
        (Op.END_EVENT, (EndCause.TAKE_FLOOR, "alice")),
        (Op.ADD_LOCUTION, ("alice", EVERYONE)),
        (Op.EXTEND_LOCUTION, ("B", (1,))),
        (Op.EXTEND_LOCUTION, ("onj", (3,))),
        (Op.EXTEND_LOCUTION, ("our.", (4,))),
        (Op.END_EVENT, (EndCause.STOP_SPEAKING, "alice")),
    ]
    assert alice.received[10].kind is Op.ADD_SILENCE


def test_case_2_the_engine_waits_for_the_text_without_diffusing():
    # la parole est accordée, mais le texte n'arrive jamais : la locution
    # d'Alice est ouverte, et le présent reste gelé juste après son ouverture
    alice = human("alice", at(0, 4, act(Action.TAKE_FLOOR)))
    engine, pilot = table([alice])
    pilot.run(until=2.0)
    assert engine.transcript.present == Marker(1, 1)
    assert shape(engine.transcript) == [("silence", 4), ("locution", "alice", "")]
    # l'ouverture et trois ticks de silence, puis sa fin avec l'ouverture de
    # la locution d'Alice (spec I.3)
    assert [op.kind for op in alice.received] == [
        Op.ADD_SILENCE,
        Op.EXTEND_SILENCE,
        Op.EXTEND_SILENCE,
        Op.EXTEND_SILENCE,
        Op.END_EVENT,
        Op.ADD_LOCUTION,
    ]


def test_case_2_no_silence_before_stop_speaking():
    alice = human("alice", at(0, 4, act(Action.TAKE_FLOOR)), at(0, 4, say("Bonjour.")))
    engine, pilot = table([alice])
    pilot.run(until=2.0)
    assert shape(engine.transcript) == [("silence", 4), ("locution", "alice", "Bonjour.")]
    assert engine.transcript.present == Marker(1, 4)


def sends(pilot, participant_id):
    """Les opérations envoyées à un participant réactif, datées."""
    return [
        (time, command.message.data)
        for time, command in pilot.commands
        if isinstance(command, SendToReactive)
        and command.participant_id == participant_id
        and command.message.type is EngineMessageType.OPERATION
    ]


def test_case_3_stop_speaking_before_the_end_of_the_diffusion():
    alice = alice_says_hello(stop_at=Marker(1, 2))
    engine, pilot = table([alice])
    pilot.run(until=1.0)
    assert shape(engine.transcript)[:2] == [("silence", 4), ("locution", "alice", "Bonjour.")]
    # la diffusion de la locution n'est pas interrompue, et le silence suit
    # sans attente indéfinie : un tick plus tard
    timeline = sends(pilot, "alice")
    last_tick = next(
        t for t, op in timeline if op.kind is Op.EXTEND_LOCUTION and op.data[0] == "our."
    )
    silence = next(t for t, op in timeline if t > last_tick and op.kind is Op.ADD_SILENCE)
    assert round(silence - last_tick, 6) == 0.1


def test_case_4_relay_between_two_reactive_participants():
    alice = alice_says_hello()
    benjamin = human(
        "benjamin",
        at(2, 3, act(Action.TAKE_FLOOR)),
        at(2, 3, say("Bonjour !")),
        at(3, 5, act(Action.STOP_SPEAKING)),
    )
    engine, pilot = table([alice, benjamin])
    pilot.run(until=2.0)
    assert shape(engine.transcript)[:4] == [
        ("silence", 4),
        ("locution", "alice", "Bonjour."),
        ("silence", 3),
        ("locution", "benjamin", "Bonjour !"),
    ]
    assert engine.transcript.event(4).type is EventType.SILENCE
    assert (alice.floors, benjamin.floors) == (1, 1)


@pytest.mark.parametrize("stop_first", [True, False])
def test_case_4_take_floor_before_the_first_tick_of_the_silence(stop_first):
    # Benjamin prend la parole pendant le même tick que la fin de parole
    # d'Alice, traitée avant ou après : il coupe la locution d'Alice à sa fin,
    # sans silence entre les deux locutions (spec I.6)
    alice = alice_says_hello()
    benjamin = human("benjamin", at(1, 4, act(Action.TAKE_FLOOR)), at(1, 4, say("Bonjour !")))
    engine, pilot = table([alice, benjamin] if stop_first else [benjamin, alice])
    pilot.run(until=2.0)
    assert shape(engine.transcript) == [
        ("silence", 4),
        ("locution", "alice", "Bonjour."),
        ("locution", "benjamin", "Bonjour !"),
    ]


def test_case_5_a_passive_speculative_participant():
    alice = alice_says_hello()
    zorro = llm("zorro")
    engine, pilot = table([alice], [zorro], latencies={"zorro": 0.05})
    pilot.run(until=1.5)
    assert shape(engine.transcript)[:2] == [("silence", 4), ("locution", "alice", "Bonjour.")]
    # Zorro reçoit le silence d'ouverture entier, puis il est interrogé lot
    # par lot ; la coupure d'Alice lui est transmise
    first = zorro.received[0]
    assert (first.kind, first.data) == (Op.ADD_SILENCE, (9, EVERYONE))
    assert zorro.asks[:2] == [(0, 0, 5), (0, 5, 10)]
    # interrogé dès l'ouverture de la locution d'Alice, puis sur son texte
    assert (1, 0, 1) in zorro.asks
    assert (1, 1, 4) in zorro.asks
    truncate = next(op for op in zorro.received if op.kind is Op.TRUNCATE)
    assert truncate.data == (Marker(0, 4),)
    # le présent ne précède jamais l'anticipation, et le LLM ne reçoit ni
    # HAS_FLOOR ni marqueur de présent
    assert engine.anticipation >= engine.transcript.present
    assert Op.ADD_SILENCE in kinds(zorro)


def test_case_6_an_llm_takes_the_floor_during_a_silence():
    alice = alice_says_hello()
    zorro = llm("zorro", segments=[(ZORRO_TEXT, True)], actions=[(2, 7, Action.TAKE_FLOOR, {})])
    engine, pilot = table([alice], [zorro], latencies={"zorro": 0.25})
    pilot.run(until=4.0)
    transcript = engine.transcript
    assert shape(transcript)[:4] == [
        ("silence", 4),
        ("locution", "alice", "Bonjour."),
        ("silence", 7),
        ("locution", "zorro", ZORRO_TEXT),
    ]
    assert transcript.event(3).duration_ticks == 15
    assert transcript.event(4).type is EventType.SILENCE
    # l'auteur est interrogé sur sa propre locution, dès son ouverture
    assert (3, 0, 1) in zorro.asks
    assert (3, 1, 6) in zorro.asks
    assert zorro.generates == 1
    # le silence tronqué est la seule coupure du silence 2 : le lot réglé
    # n'est pas redemandé
    assert zorro.asks.count((2, 5, 10)) == 1
    assert not any(ask[0] == 2 and ask[1] == 5 and ask[2] == 6 for ask in zorro.asks)


def test_case_6_the_present_waits_for_the_generation():
    # l'ouverture de la locution de Zorro est diffusée aussitôt ; son premier
    # tick de texte attend qu'elle soit générée et la frontière 1 réglée :
    # plus d'une période de rythme passe entre les deux
    alice = alice_says_hello()
    zorro = llm("zorro", segments=[(ZORRO_TEXT, True)], actions=[(2, 7, Action.TAKE_FLOOR, {})])
    engine, pilot = table([alice], [zorro], latencies={"zorro": 0.5})
    pilot.run(until=5.0)
    timeline = sends(pilot, "alice")
    zorro_start = next(
        i
        for i, (_, op) in enumerate(timeline)
        if op.kind is Op.ADD_LOCUTION and op.data[0] == "zorro"
    )
    opening, first_text_tick = timeline[zorro_start][0], timeline[zorro_start + 1][0]
    assert timeline[zorro_start + 1][1].kind is Op.EXTEND_LOCUTION
    assert first_text_tick - opening > 0.5


def test_case_7_an_llm_takes_the_floor_in_the_middle_of_a_locution():
    alice = alice_says_hello(stop_at=Marker(1, 3))
    zorro = llm("zorro", segments=[(ZORRO_TEXT, True)], actions=[(1, 3, Action.TAKE_FLOOR, {})])
    engine, pilot = table([alice], [zorro], latencies={"zorro": 0.25})
    pilot.run(until=3.0)
    transcript = engine.transcript
    assert shape(transcript)[:3] == [
        ("silence", 4),
        ("locution", "alice", "Bonj"),
        ("locution", "zorro", ZORRO_TEXT),
    ]
    # la prise de parole n'implique aucune annotation
    assert transcript.event(1).annotations == {}
    # le tick non diffusé ne l'est jamais : la voie humaine est append-only
    alice_text = [op.data[0] for op in alice.received if op.kind is Op.EXTEND_LOCUTION]
    assert "our." not in alice_text
    assert Op.TRUNCATE not in kinds(alice)
    # Zorro reçoit la troncature de la locution d'Alice
    truncates = [op.data for op in zorro.received if op.kind is Op.TRUNCATE]
    assert (Marker(1, 3),) in truncates
    # la locution tronquée est diffusée jusqu'au point d'action, puis celle de
    # Zorro
    assert [op.data[0] for op in alice.received if op.kind is Op.ADD_LOCUTION] == [
        "alice",
        "zorro",
    ]
    asks = [(c.event_index, c.start) for _, c in pilot.commands if isinstance(c, Ask)]
    assert (1, 2) not in asks


ACCEPTED, COMPLETED, DONE = Outcome.ACCEPTED, Outcome.COMPLETED, CompletionResult.DONE
RAISE = AnnotationType.HAND_RAISE


def test_case_8_opening_ticks_and_ends_in_the_same_movement():
    # Benjamin prend la parole pendant le premier tick du silence 2 : un
    # silence d'un tick, l'ouverture comprise ; chaque fin part avec
    # l'ouverture qui suit
    alice = alice_says_hello()
    benjamin = human("benjamin", at(2, 2, act(Action.TAKE_FLOOR)))
    engine, pilot = table([alice, benjamin])
    pilot.run(until=1.5)
    assert shape(engine.transcript) == [
        ("silence", 4),
        ("locution", "alice", "Bonjour."),
        ("silence", 2),
        ("locution", "benjamin", ""),
    ]
    assert [op.kind for op in benjamin.received][-5:] == [
        Op.END_EVENT,
        Op.ADD_SILENCE,
        Op.EXTEND_SILENCE,
        Op.END_EVENT,
        Op.ADD_LOCUTION,
    ]
    assert outcomes(alice) == [
        (n, outcome, None if outcome is ACCEPTED else DONE)
        for n in (1, 2, 3)
        for outcome in (ACCEPTED, COMPLETED)
    ]
    assert outcomes(benjamin) == [(1, ACCEPTED, None), (1, COMPLETED, DONE)]


def test_case_8_with_an_llm_a_floor_can_fall_at_the_silence_opening():
    # avec Zorro, lent, la frontière 1 du silence 2 attend sa réponse : la
    # prise de parole de Benjamin, reçue pendant cette attente, y est
    # traitée, et le silence dure 0 s
    alice = alice_says_hello()
    benjamin = human("benjamin", at(2, 1, act(Action.TAKE_FLOOR)))
    engine, pilot = table([alice, benjamin], [llm("zorro")], latencies={"zorro": 0.3})
    pilot.run(until=3.0)
    assert shape(engine.transcript)[2:4] == [("silence", 1), ("locution", "benjamin", "")]


GREETING = "Bonjour, comment allez-vous aujourd'hui mes amis ?"


def case_9(*benjamin_steps):
    alice = human("alice", at(0, 4, act(Action.TAKE_FLOOR)), at(0, 4, say(GREETING)))
    benjamin = human("benjamin", *benjamin_steps)
    zorro = llm("zorro", segments=[("Pardon.", True)], actions=[(1, 7, Action.TAKE_FLOOR, {})])
    engine, pilot = table([alice, benjamin], [zorro])
    pilot.run(until=4.0)
    texts = [r.completion.ticks for r in alice.replies if r.completion and r.completion.ticks]
    return engine, zorro, benjamin, texts


def test_case_9_a_human_gesture_throws_an_anticipated_llm_cut_away():
    # Benjamin lève la main au milieu de « Bonjour, », avant la coupure de
    # Zorro à 7 : la coupure est jetée, Alice garde la parole et son texte
    engine, zorro, benjamin, texts = case_9(at(1, 3, act(Action.RAISE_HAND)))
    locution = engine.transcript.event(1)
    assert shape(engine.transcript)[1] == ("locution", "alice", GREETING)
    assert locution.end is None
    assert annotations(locution) == [(4, RAISE, "benjamin")]
    assert (1, 4, 9) in zorro.asks
    assert outcomes(benjamin)[-1] == (1, COMPLETED, CompletionResult.INSCRIBED)
    assert texts == [TextTicks(17, 0, 17)]


def test_case_9_without_gesture_the_cut_is_heard_and_the_rest_dropped():
    engine, zorro, benjamin, texts = case_9()
    assert shape(engine.transcript)[1:3] == [
        ("locution", "alice", "Bonjour, comment"),
        ("locution", "zorro", "Pardon."),
    ]
    assert texts == [TextTicks(6, 11, 17)]


@pytest.mark.parametrize("zorro_action", [None, Action.TAKE_FLOOR, Action.RAISE_HAND])
def test_case_10_a_human_cut_at_a_waiting_frontier(zorro_action):
    # Zorro est lent ; Benjamin prend la parole quand le présent attend la
    # réponse de Zorro à la frontière 7 de la locution d'Alice. Zorro ne fait
    # rien, prend la parole — sa coupure cède à celle de Benjamin — ou lève
    # la main — l'annotation est inscrite avec la coupure de Benjamin
    actions = [(1, 7, zorro_action, {})] if zorro_action else []
    alice = human(
        "alice", at(0, 4, act(Action.TAKE_FLOOR)), at(0, 4, say("Bonjour, comment allez-vous ?"))
    )
    benjamin = human("benjamin", at(1, 7, act(Action.TAKE_FLOOR)))
    zorro = llm("zorro", segments=[("Pardon.", True)], actions=actions)
    engine, pilot = table([alice, benjamin], [zorro], latencies={"zorro": 1.0})
    pilot.run(until=6.0)
    locution = engine.transcript.event(1)
    assert shape(engine.transcript)[1:3] == [
        ("locution", "alice", "Bonjour, comment"),
        ("locution", "benjamin", ""),
    ]
    assert locution.end == EventEnd(EndCause.TAKE_FLOOR, "benjamin")
    expected = [(7, RAISE, "zorro")] if zorro_action is Action.RAISE_HAND else []
    assert annotations(locution) == expected
    assert outcomes(benjamin) == [(1, ACCEPTED, None), (1, COMPLETED, DONE)]


def test_case_11_an_aside_end_event_and_silence_in_the_same_movement():
    # Alice déclenche un aparté avec Benjamin ; pendant le même tick, Charlie
    # lève la main et Benjamin prend la parole, après elle
    alice = human(
        "alice",
        at(0, 4, act(Action.ASIDE_START, participants=["alice", "benjamin"])),
        at(3, 1, act(Action.ASIDE_END)),
    )
    charlie = human("charlie", at(0, 4, act(Action.RAISE_HAND)))
    benjamin = human("benjamin", at(0, 4, act(Action.TAKE_FLOOR)))
    engine, pilot = table([alice, charlie, benjamin])
    pilot.run(until=3.0)
    events = engine.transcript.events
    assert [e.type for e in events][:6] == [
        EventType.SILENCE,
        EventType.ASIDE_START,
        EventType.SILENCE,  # 0 s : Benjamin le coupe à sa frontière 1
        EventType.LOCUTION,
        EventType.ASIDE_END,
        EventType.SILENCE,
    ]
    assert events[0].end == EventEnd(EndCause.ASIDE_START, "alice")
    assert events[2].duration_ticks == 1
    assert events[2].end == EventEnd(EndCause.TAKE_FLOOR, "benjamin")
    # Charlie reçoit l'événement d'aparté, puis rien de ce qui s'y passe ; sa
    # main est inscrite à la fin de l'aparté
    assert [op.kind for op in charlie.received][4:8] == [
        Op.END_EVENT,
        Op.ADD_EVENT,
        Op.SKIP_EVENT,
        Op.SKIP_EVENT,
    ]
    assert annotations(events[5]) == [(1, RAISE, "charlie")]
    assert "[Fin d'aparté]\n[Charlie lève la main]" in render_view(charlie.replica, "charlie")
    assert outcomes(charlie)[-1] == (1, COMPLETED, CompletionResult.INSCRIBED)


def test_case_12_an_llm_cut_before_its_first_word():
    # le moteur piloté à la main : Alice transmet « Bonjour. » ; Zorro prend
    # la parole à la fin de son texte, et sa génération tarde ; Benjamin le
    # coupe à la frontière 1 de sa locution, sans attendre son premier mot
    engine = Engine(PEOPLE, reactive_ids=["alice", "benjamin"], speculative_ids=["zorro"])
    generates = []

    def until(condition, commands):
        while True:
            generates.extend(c for c in commands if isinstance(c, Generate))
            asks = [c for c in commands if isinstance(c, Ask)]
            if asks:
                ask = asks[0]
                cut = ask.event_index == 1 and ask.start < 4 <= ask.end
                actions = [Interruption(4, Action.TAKE_FLOOR)] if cut else []
                commands = engine.handle(AskAnswered(ask.request_id, actions))
            elif condition():
                return
            else:
                commands = engine.handle(WaitElapsed(engine._wait))

    def send(participant_id, message, seq):
        numbered = ParticipantMessage(message.type, message.data, seq)
        return engine.handle(MessagesReceived(((participant_id, numbered),)))

    def present():
        return engine.transcript.present

    until(lambda: present() >= Marker(0, 4), engine.start())
    until(lambda: present() >= Marker(1, 1), send("alice", act(Action.TAKE_FLOOR), 1))
    until(lambda: present() >= Marker(2, 1), send("alice", say("Bonjour."), 2))
    assert present() == Marker(2, 1)
    assert shape(engine.transcript)[2] == ("locution", "zorro", "")
    commands = send("benjamin", act(Action.TAKE_FLOOR), 1)
    assert Cancel(generates[0].request_id) in commands
    engine.handle(SegmentGenerated(generates[0].request_id, LlmSegment("Je réfléchis.", True)))
    assert shape(engine.transcript)[1:4] == [
        ("locution", "alice", "Bonjour."),
        ("locution", "zorro", ""),
        ("locution", "benjamin", ""),
    ]
    assert engine.transcript.event(1).end == EventEnd(EndCause.TAKE_FLOOR, "zorro")
    assert engine.transcript.event(2).end == EventEnd(EndCause.TAKE_FLOOR, "benjamin")


def test_case_12_the_cut_does_not_wait_for_the_generation():
    # Zorro (0,5 s par demande) prend la parole à la fin de « Bonjour. » ; sa
    # demande sur l'ouverture de sa locution passe avant sa génération : la
    # frontière 1 est réglée après une demande, et Benjamin le coupe sans
    # attendre que son premier segment soit généré
    zorro = llm(
        "zorro", segments=[("Je réfléchis.", True)], actions=[(1, 4, Action.TAKE_FLOOR, {})]
    )
    benjamin = human("benjamin", at(2, 1, act(Action.TAKE_FLOOR)))
    engine, pilot = table([alice_says_hello(), benjamin], [zorro], latencies={"zorro": 0.5})
    pilot.run(until=4.0)
    assert shape(engine.transcript)[2:4] == [
        ("locution", "zorro", ""),
        ("locution", "benjamin", ""),
    ]
    opened = {
        op.data[0]: time
        for time, op in sends(pilot, "benjamin")
        if op.kind is Op.ADD_LOCUTION
    }
    assert opened["benjamin"] - opened["zorro"] < 0.6  # une demande, pas deux
    commands = [c for _, c in pilot.commands if isinstance(c, (Ask, Generate))]
    zorro_opening = next(
        i
        for i, c in enumerate(commands)
        if isinstance(c, Ask) and (c.event_index, c.start) == (2, 0)
    )
    assert isinstance(commands[zorro_opening + 1], Generate)
