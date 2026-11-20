"""Les règles du moteur au-delà des cas de doc/moteur-cas.md : coupures
entre humains et LLM, insertions, arbitrage, actions invalides
(conception 4.2 à 4.4)."""

import logging

from jidar.protocol import RejectReason
from jidar.transcript import AnnotationType, EndCause, EventEnd, EventType, Marker, render_view
from test_jidar.test_engine.helpers import (
    GREETING,
    Action,
    Op,
    act,
    annotations,
    at,
    human,
    kinds,
    llm,
    rejections,
    say,
    shape,
    table,
)

ZORRO_TEXT = "Je m'appelle Zorro, je suis un LLM."


def alice_greets(text: str = GREETING, stop_at: tuple[int, int] = (1, 9)):
    return human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say(text)),
        at(*stop_at, act(Action.STOP_SPEAKING)),
    )


def test_a_human_cuts_an_llm_locution():
    alice = human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say("Bonjour.")),
        at(1, 4, act(Action.STOP_SPEAKING)),
    )
    benjamin = human("benjamin", at(3, 4, act(Action.TAKE_FLOOR)), at(3, 4, say("Attends.")))
    zorro = llm("zorro", segments=[(ZORRO_TEXT, True)], actions=[(2, 7, Action.TAKE_FLOOR, {})])
    engine, pilot = table([alice, benjamin], [zorro])
    pilot.run(until=4.0)
    # la fin non entendue de la locution de Zorro est jetée
    assert shape(engine.transcript)[3:5] == [
        ("locution", "zorro", "Je m"),
        ("locution", "benjamin", "Attends."),
    ]
    assert (Marker(3, 4),) in [op.data for op in zorro.received if op.kind is Op.TRUNCATE]


def test_a_human_insertion_keeps_the_human_text():
    # Benjamin lève la main au présent (1, 2), au milieu de « Bonjour » : la
    # main est levée à la frontière entre mots suivante, et le texte d'Alice
    # est conservé
    alice = alice_greets()
    benjamin = human("benjamin", at(1, 3, act(Action.RAISE_HAND)))
    zorro = llm("zorro")
    engine, pilot = table([alice, benjamin], [zorro])
    pilot.run(until=3.0)
    locution = engine.transcript.event(1)
    assert locution.text == GREETING
    assert annotations(locution) == [(4, AnnotationType.HAND_RAISE, "benjamin")]
    # les LLM sont réinterrogés sur la fin du texte, depuis la frontière
    assert (1, 4, 9) in zorro.asks
    # la voie réactive reçoit l'annotation juste après le tick qu'elle ferme
    received = [(op.kind, op.data[0]) for op in alice.received if op.kind is not Op.EXTEND_SILENCE]
    raise_index = received.index((Op.ADD_ANNOTATION, AnnotationType.HAND_RAISE))
    assert received[raise_index - 1] == (Op.EXTEND_LOCUTION, "our,")


def test_an_llm_insertion_keeps_the_human_text():
    alice = alice_greets()
    zorro = llm("zorro", actions=[(1, 4, Action.RAISE_HAND, {})])
    engine, pilot = table([alice], [zorro])
    pilot.run(until=3.0)
    locution = engine.transcript.event(1)
    assert locution.text == GREETING
    assert annotations(locution) == [(4, AnnotationType.HAND_RAISE, "zorro")]
    # le lot réglé jusqu'à la frontière n'est pas redemandé ; la fin l'est
    asks = [ask for ask in zorro.asks if ask[0] == 1]
    assert asks == [(1, 0, 1), (1, 1, 6), (1, 4, 9), (1, 9, 11)]


def test_an_insertion_on_an_llm_locution_regenerates_the_rest():
    alice = human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say("Bonjour.")),
        at(1, 4, act(Action.STOP_SPEAKING)),
    )
    zorro = llm(
        "zorro",
        segments=[(ZORRO_TEXT, True), (" Bonjour Yoko.", True)],
        actions=[(2, 7, Action.TAKE_FLOOR, {})],
    )
    yoko = llm("yoko", actions=[(3, 3, Action.RAISE_HAND, {})])
    engine, pilot = table([alice], [zorro, yoko])
    pilot.run(until=4.0)
    locution = engine.transcript.event(3)
    assert (locution.speaker, locution.text) == ("zorro", "Je Bonjour Yoko.")
    assert annotations(locution) == [(3, AnnotationType.HAND_RAISE, "yoko")]
    assert zorro.generates == 2


def test_an_llm_starts_a_silence_on_its_own_locution():
    alice = human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say("Bonjour.")),
        at(1, 4, act(Action.STOP_SPEAKING)),
    )
    zorro = llm(
        "zorro",
        segments=[(ZORRO_TEXT, True)],
        actions=[(2, 7, Action.TAKE_FLOOR, {}), (3, 6, Action.START_SILENCE, {})],
    )
    engine, pilot = table([alice], [zorro])
    pilot.run(until=4.0)
    assert shape(engine.transcript)[3] == ("locution", "zorro", "Je m'appelle")
    assert engine.transcript.event(3).end == EventEnd(EndCause.START_SILENCE, "zorro")
    assert engine.transcript.event(4).type is EventType.SILENCE


def test_an_invalid_llm_action_is_ignored(caplog):
    # lever la main au milieu d'un mot est une action discrète invalide
    alice = alice_greets()
    zorro = llm("zorro", actions=[(1, 3, Action.RAISE_HAND, {})])
    engine, pilot = table([alice], [zorro])
    with caplog.at_level(logging.WARNING, logger="jidar.engine.engine"):
        pilot.run(until=3.0)
    assert engine.transcript.event(1).annotations == {}
    assert "au milieu d'un mot" in caplog.text


def test_the_earliest_frontier_wins():
    alice = human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say("Bonjour.")),
        at(1, 4, act(Action.STOP_SPEAKING)),
    )
    zorro = llm("zorro", actions=[(2, 9, Action.RAISE_HAND, {})])
    yoko = llm("yoko", segments=[("Moi d'abord.", True)], actions=[(2, 7, Action.TAKE_FLOOR, {})])
    engine, pilot = table([alice], [zorro, yoko])
    pilot.run(until=4.0)
    assert shape(engine.transcript)[2:4] == [("silence", 7), ("locution", "yoko", "Moi d'abord.")]
    assert engine.transcript.event(2).annotations == {}


def test_insertions_and_one_cut_at_the_same_frontier():
    alice = human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say("Bonjour.")),
        at(1, 4, act(Action.STOP_SPEAKING)),
    )
    zorro = llm("zorro", actions=[(2, 7, Action.RAISE_HAND, {})])
    yoko = llm("yoko", segments=[("Moi.", True)], actions=[(2, 7, Action.TAKE_FLOOR, {})])
    engine, pilot = table([alice], [zorro, yoko])
    pilot.run(until=4.0)
    assert annotations(engine.transcript.event(2)) == [(7, AnnotationType.HAND_RAISE, "zorro")]
    assert shape(engine.transcript)[3] == ("locution", "yoko", "Moi.")


def test_two_llms_taking_the_floor_at_the_same_frontier_are_arbitrated():
    def play(seed):
        alice = human(
            "alice",
            at(0, 4, act(Action.TAKE_FLOOR)),
            at(0, 4, say("Bonjour.")),
            at(1, 4, act(Action.STOP_SPEAKING)),
        )
        zorro = llm("zorro", segments=[("Zorro.", True)], actions=[(2, 7, Action.TAKE_FLOOR, {})])
        yoko = llm("yoko", segments=[("Yoko.", True)], actions=[(2, 7, Action.TAKE_FLOOR, {})])
        engine, pilot = table([alice], [zorro, yoko], seed=seed)
        pilot.run(until=4.0)
        assert zorro.generates + yoko.generates == 1
        return shape(engine.transcript)[3][1]

    winners = {play(seed) for seed in range(8)}
    assert winners == {"zorro", "yoko"}
    assert play(3) == play(3)


def test_a_human_insertion_discards_the_anticipated_llm_floor():
    # Zorro a déjà pris la parole à la frontière 8 du silence, par
    # anticipation ; Benjamin lève la main au présent (2, 7) : tout ce qui
    # suit est remis en cause, y compris la locution de Zorro
    alice = human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say("Bonjour.")),
        at(1, 4, act(Action.STOP_SPEAKING)),
    )
    benjamin = human("benjamin", at(2, 8, act(Action.RAISE_HAND)))
    zorro = llm("zorro", segments=[(ZORRO_TEXT, True)], actions=[(2, 9, Action.TAKE_FLOOR, {})])
    engine, pilot = table([alice, benjamin], [zorro])
    pilot.run(until=4.0)
    assert zorro.generates == 1
    assert all(event.speaker != "zorro" for event in engine.transcript.events)
    assert annotations(engine.transcript.event(2)) == [(8, AnnotationType.HAND_RAISE, "benjamin")]
    assert Op.TRUNCATE in kinds(zorro)


def test_floor_requests_of_the_same_tick_are_taken_in_turn():
    # Alice et Benjamin prennent la parole pendant le même tick : la requête
    # d'Alice, la première, clôt la frontière ; celle de Benjamin coupe la
    # locution d'Alice à sa frontière 1 (spec II.5)
    alice = human("alice", at(0, 4, act(Action.TAKE_FLOOR)))
    benjamin = human("benjamin", at(0, 4, act(Action.TAKE_FLOOR)))
    engine, pilot = table([alice, benjamin])
    pilot.run(until=1.0)
    assert shape(engine.transcript)[1:3] == [
        ("locution", "alice", ""),
        ("locution", "benjamin", ""),
    ]
    assert engine.transcript.event(1).end == EventEnd(EndCause.TAKE_FLOOR, "benjamin")
    assert render_view(alice.replica, "alice").split("\n")[1] == (
        "[MJ Alice parle] [Benjamin coupe la parole]"
    )


def test_out_of_turn_messages_are_refused(caplog):
    benjamin = human(
        "benjamin", at(0, 4, say("Coucou.")), at(0, 5, act(Action.STOP_SPEAKING))
    )
    engine, pilot = table([benjamin])
    with caplog.at_level(logging.INFO, logger="jidar.engine.engine"):
        pilot.run(until=1.0)
    assert [event.type for event in engine.transcript.events] == [EventType.SILENCE]
    # irrecevables (spec II.5) ; une situation normale (spec II.1), pas une
    # anomalie du moteur
    assert rejections(benjamin) == [RejectReason.NOT_SPEAKING, RejectReason.NOT_SPEAKING]
    assert not caplog.records


def test_a_human_extends_the_locution_chunk_by_chunk():
    alice = human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say("Bonjour,")),
        at(1, 2, say("comment allez-vous ?")),
    )
    engine, pilot = table([alice])
    pilot.run(until=2.0)
    assert shape(engine.transcript)[1] == ("locution", "alice", GREETING)


class _CountingArbitration:
    """Une politique d'arbitrage qui compte ses consultations."""

    def __init__(self):
        self.calls = []

    def choose(self, candidates, transcript):
        self.calls.append(list(candidates))
        return sorted(candidates)[0]


def test_arbitration_is_consulted_only_between_several_candidates():
    alice = human("alice", at(0, 4, act(Action.TAKE_FLOOR)), at(0, 4, say("Bonjour.")))
    zorro = llm("zorro", segments=[("Salut.", True)], actions=[(1, 3, Action.TAKE_FLOOR, {})])
    arbitration = _CountingArbitration()
    engine, pilot = table([alice], [zorro], arbitration=arbitration)
    pilot.run(until=2.0)
    assert alice.floors == 1 and zorro.generates == 1
    assert arbitration.calls == []


def test_a_pointless_cut_does_not_defeat_a_valid_one():
    # Alice, qui a déjà la parole, la redemande au moment où Benjamin la
    # prend : seule la coupure de Benjamin compte, quel que soit le tirage
    def play(seed):
        alice = human(
            "alice",
            at(0, 4, act(Action.TAKE_FLOOR)),
            at(0, 4, say(GREETING)),
            at(1, 3, act(Action.TAKE_FLOOR)),
        )
        benjamin = human("benjamin", at(1, 3, act(Action.TAKE_FLOOR)))
        _, pilot = table([alice, benjamin], seed=seed)
        pilot.run(until=2.0)
        return benjamin.floors

    assert {play(seed) for seed in range(8)} == {1}
