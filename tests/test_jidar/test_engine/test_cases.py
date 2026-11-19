"""Les cas de comportement du moteur (doc/moteur-cas.md, cas 1 à 7), joués
en temps virtuel avec des participants scriptés (X = 10, M = 5)."""

import pytest

from jidar.engine import Ask, Cancel, SendToReactive, Wait
from jidar.protocol import EngineMessageType
from jidar.transcript import EndCause, EventType, Marker
from test_jidar.test_engine.helpers import (
    EVERYONE,
    Action,
    Op,
    act,
    at,
    human,
    kinds,
    llm,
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
    # Benjamin prend la parole en même temps que la fin de parole d'Alice —
    # reçue avant, ou après la décision de lui donner la parole : aucun
    # silence entre les deux locutions, la fin de parole est sans effet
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
    # la demande en cours à la prise de parole est annulée
    assert any(isinstance(command, Cancel) for _, command in pilot.commands)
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
