"""Une coupure LLM anticipée, puis remise en cause par un geste humain placé
avant elle (spec I.3, conception 4.4) : la parole revient à celui qui
l'avait, et le texte d'un humain n'est pas perdu."""

from jidar.transcript import AnnotationType, EndCause, EventEnd, EventType
from test_jidar.test_engine.helpers import (
    Action,
    act,
    annotations,
    at,
    human,
    llm,
    say,
    shape,
    table,
)

# B|onj|our,| c|omm|ent| all|ez-v|ous| auj|ourd|'hu|i| m|es| am|is ? — 17
# ticks ; frontières entre mots : 3, 6, 9, 13, 15, 17
LONG = "Bonjour, comment allez-vous aujourd'hui mes amis ?"
RAISE = AnnotationType.HAND_RAISE
ASIDE = {"participants": ["alice", "charlie"]}


def speakers(engine):
    return [e.speaker for e in engine.transcript.events if e.type is EventType.LOCUTION]


def types(engine):
    return [event.type for event in engine.transcript.events]


def test_the_floor_goes_back_to_the_llm_that_was_cut():
    # Yoko parle ; Zorro la coupe à 9, par anticipation ; Alice lève la main
    # au présent (1, 4), inscrite à 6 : la coupure de Zorro est jetée, Yoko
    # a de nouveau la parole et la suite de sa locution est régénérée
    alice = human("alice", at(1, 5, act(Action.RAISE_HAND)))
    yoko = llm(
        "yoko", segments=[(LONG, True), (" oui.", True)], actions=[(0, 4, Action.TAKE_FLOOR, {})]
    )
    zorro = llm("zorro", segments=[("Pardon.", True)], actions=[(1, 10, Action.TAKE_FLOOR, {})])
    engine, pilot = table([alice], [yoko, zorro])
    pilot.run(until=4.0)
    assert shape(engine.transcript)[1] == ("locution", "yoko", "Bonjour, comment oui.")
    assert engine.transcript.event(1).end == EventEnd(EndCause.STOP_SPEAKING, "yoko")
    assert annotations(engine.transcript.event(1)) == [(7, RAISE, "alice")]
    assert speakers(engine) == ["yoko"]
    assert (yoko.generates, zorro.generates) == (2, 1)
    # le moteur n'est pas bloqué : le silence a suivi, et il est diffusé
    assert engine.transcript.event(2).type is EventType.SILENCE
    assert engine.transcript.present.event_index == 2


def test_the_floor_goes_back_to_the_llm_cut_by_an_aside():
    # même situation, la coupure anticipée est un aparté du MJ (LLM)
    benjamin = human("benjamin", at(1, 5, act(Action.RAISE_HAND)))
    yoko = llm(
        "yoko", segments=[(LONG, True), (" oui.", True)], actions=[(0, 4, Action.TAKE_FLOOR, {})]
    )
    alice = llm("alice", actions=[(1, 10, Action.ASIDE_START, ASIDE)])
    engine, pilot = table([benjamin], [yoko, alice])
    pilot.run(until=4.0)
    assert shape(engine.transcript)[1] == ("locution", "yoko", "Bonjour, comment oui.")
    assert EventType.ASIDE_START not in types(engine)
    assert engine.transcript.present.event_index == 2


def alice_speaks(*steps):
    return human(
        "alice", at(0, 4, act(Action.TAKE_FLOOR)), at(0, 4, say(LONG)), *steps
    )


def test_a_human_keeps_the_floor_and_the_text():
    # Zorro coupe Alice à 6, par anticipation ; Benjamin lève la main au
    # présent (1, 2), inscrite à 3 : la coupure est jetée, le texte d'Alice
    # au-delà de 6 est remis, et elle a toujours la parole
    alice = alice_speaks(at(1, 18, act(Action.STOP_SPEAKING)))
    benjamin = human("benjamin", at(1, 3, act(Action.RAISE_HAND)))
    zorro = llm("zorro", segments=[("Pardon.", True)], actions=[(1, 7, Action.TAKE_FLOOR, {})])
    engine, pilot = table([alice, benjamin], [zorro])
    pilot.run(until=4.0)
    locution = engine.transcript.event(1)
    assert (locution.speaker, locution.text) == ("alice", LONG)
    assert locution.end == EventEnd(EndCause.STOP_SPEAKING, "alice")
    assert annotations(locution) == [(4, RAISE, "benjamin")]
    assert speakers(engine) == ["alice"]
    assert engine.transcript.event(2).type is EventType.SILENCE


def test_what_a_human_sends_after_an_anticipated_cut_is_kept():
    # après la coupure anticipée de Zorro (réglée dès le tick 1), Alice
    # transmet encore un morceau, puis sa fin de parole : gardés tant que le
    # présent n'a pas atteint la coupure, remis quand elle est jetée
    alice = human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say("Bonjour, comment allez-vous")),
        at(1, 3, say("aujourd'hui mes amis ?")),
        at(1, 3, act(Action.STOP_SPEAKING)),
    )
    benjamin = human("benjamin", at(1, 4, act(Action.RAISE_HAND)))
    zorro = llm("zorro", segments=[("Pardon.", True)], actions=[(1, 7, Action.TAKE_FLOOR, {})])
    engine, pilot = table([alice, benjamin], [zorro])
    pilot.run(until=4.0)
    locution = engine.transcript.event(1)
    assert locution.text == LONG
    assert locution.end == EventEnd(EndCause.STOP_SPEAKING, "alice")
    assert speakers(engine) == ["alice"]


def test_what_was_kept_is_dropped_once_the_cut_is_heard():
    # sans geste, la coupure de Zorro est entendue : ce qu'Alice a transmis
    # au-delà est jeté, comme pour toute coupure
    alice = human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say("Bonjour, comment allez-vous")),
        at(1, 2, say("aujourd'hui mes amis ?")),
        at(2, 2, say("Vous m'entendez ?")),
    )
    benjamin = human("benjamin", at(2, 3, act(Action.RAISE_HAND)))
    zorro = llm(
        "zorro",
        segments=[("Pardon, une question.", True), (" question.", True)],
        actions=[(1, 7, Action.TAKE_FLOOR, {})],
    )
    engine, pilot = table([alice, benjamin], [zorro])
    pilot.run(until=4.0)
    assert shape(engine.transcript)[1] == ("locution", "alice", "Bonjour, comment")
    assert engine.transcript.event(1).end == EventEnd(EndCause.TAKE_FLOOR, "zorro")
    assert speakers(engine) == ["alice", "zorro"]


def test_a_human_keeps_the_text_cut_by_an_anticipated_aside():
    benjamin = human(
        "benjamin", at(0, 4, act(Action.TAKE_FLOOR)), at(0, 4, say(LONG))
    )
    charlie = human("charlie", at(1, 3, act(Action.RAISE_HAND)))
    alice = llm("alice", actions=[(1, 7, Action.ASIDE_START, ASIDE)])
    engine, pilot = table([benjamin, charlie], [alice])
    pilot.run(until=4.0)
    locution = engine.transcript.event(1)
    assert (locution.text, locution.end) == (LONG, None)
    assert annotations(locution) == [(4, RAISE, "charlie")]
    assert types(engine) == [EventType.SILENCE, EventType.LOCUTION]


def test_an_aside_stands_when_a_gesture_falls_at_its_frontier():
    # Charlie lève la main au présent (1, 4), au milieu de « comment » : la
    # première frontière permise est 6, celle de l'aparté anticipé. Les
    # actions d'une même frontière sont indépendantes : l'aparté tient
    benjamin = human(
        "benjamin", at(0, 4, act(Action.TAKE_FLOOR)), at(0, 4, say(LONG))
    )
    charlie = human("charlie", at(1, 5, act(Action.RAISE_HAND)))
    alice = llm("alice", actions=[(1, 7, Action.ASIDE_START, ASIDE)])
    engine, pilot = table([benjamin, charlie], [alice])
    pilot.run(until=4.0)
    locution = engine.transcript.event(1)
    assert locution.text == "Bonjour, comment"
    assert locution.end == EventEnd(EndCause.ASIDE_START, "alice")
    assert annotations(locution) == [(7, RAISE, "charlie")]
    assert types(engine)[2:4] == [EventType.ASIDE_START, EventType.SILENCE]
    assert engine.transcript.event(3).visibility == {"alice", "charlie"}


def test_cuts_stacked_ahead_of_the_present_are_all_undone():
    # Zorro coupe Alice à 6 ; Yoko coupe Zorro à 2 ; tout cela par
    # anticipation. Benjamin lève la main avant : Alice retrouve la parole
    # et son texte
    alice = alice_speaks()
    benjamin = human("benjamin", at(1, 3, act(Action.RAISE_HAND)))
    zorro = llm(
        "zorro",
        segments=[("Pardon, une question importante.", True)],
        actions=[(1, 7, Action.TAKE_FLOOR, {})],
    )
    yoko = llm("yoko", segments=[("Moi d'abord.", True)], actions=[(2, 3, Action.TAKE_FLOOR, {})])
    engine, pilot = table([alice, benjamin], [zorro, yoko])
    pilot.run(until=4.0)
    assert shape(engine.transcript)[1:] == [("locution", "alice", LONG)]
    assert annotations(engine.transcript.event(1)) == [(4, RAISE, "benjamin")]
    assert (zorro.generates, yoko.generates) == (1, 1)
