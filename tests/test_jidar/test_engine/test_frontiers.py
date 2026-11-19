"""Une frontière à la fois (spec I.3, conception 4.2 et 4.4) : une coupure
humaine attend le règlement de sa frontière ; une action qui arrive à une
frontière déjà décidée est arbitrée contre la décision."""

import logging

from jidar.transcript import AnnotationType, EndCause, EventEnd, EventType, Marker
from test_jidar.test_engine.helpers import (
    Action,
    Op,
    act,
    annotations,
    at,
    human,
    kinds,
    llm,
    say,
    shape,
    table,
)

RAISE = AnnotationType.HAND_RAISE
SLOW = 1.0  # Zorro met une seconde à répondre : la frontière 6 attend


def speakers(engine):
    return [e.speaker for e in engine.transcript.events if e.type is EventType.LOCUTION]


# --- une coupure humaine au présent, avant le règlement de sa frontière


def test_a_human_cut_waits_for_the_settlement_of_its_frontier():
    # le lot ]5, 10] est en cours quand le présent atteint (0, 6) : la prise de
    # parole de Benjamin attend, sans rien changer au transcript
    benjamin = human("benjamin", at(0, 6, act(Action.TAKE_FLOOR)))
    engine, pilot = table([benjamin], [llm("zorro")], latencies={"zorro": SLOW})
    pilot.run(until=1.9)
    assert engine.transcript.present == Marker(0, 6)
    assert len(engine.transcript) == 1
    assert engine.transcript.event(0).end is None
    pilot.run(until=3.0)
    assert engine.transcript.event(0).duration_ticks == 6
    assert engine.transcript.event(0).end == EventEnd(EndCause.TAKE_FLOOR, "benjamin")
    assert speakers(engine) == ["benjamin"]


def test_an_llm_cut_yields_to_a_waiting_human_cut_and_an_insertion_stays():
    # à la frontière 6, Zorro prend la parole et Yoko lève la main, pendant
    # que la prise de parole de Benjamin attend : la coupure humaine
    # l'emporte, l'insertion est gardée
    benjamin = human("benjamin", at(0, 6, act(Action.TAKE_FLOOR)))
    zorro = llm("zorro", segments=[("Pardon.", True)], actions=[(0, 6, Action.TAKE_FLOOR, {})])
    yoko = llm("yoko", actions=[(0, 6, Action.RAISE_HAND, {})])
    engine, pilot = table([benjamin], [zorro, yoko], latencies={"zorro": SLOW, "yoko": SLOW})
    pilot.run(until=3.0)
    assert engine.transcript.event(0).end == EventEnd(EndCause.TAKE_FLOOR, "benjamin")
    assert annotations(engine.transcript.event(0)) == [(6, RAISE, "yoko")]
    assert speakers(engine) == ["benjamin"]


def test_waiting_human_cuts_at_the_same_frontier_are_arbitrated():
    def play(seed):
        benjamin = human("benjamin", at(0, 6, act(Action.TAKE_FLOOR)))
        charlie = human("charlie", at(0, 6, act(Action.TAKE_FLOOR)))
        engine, pilot = table(
            [benjamin, charlie], [llm("zorro")], latencies={"zorro": SLOW}, seed=seed
        )
        pilot.run(until=3.0)
        assert len(speakers(engine)) == 1
        return speakers(engine)[0]

    assert {play(seed) for seed in range(8)} == {"benjamin", "charlie"}


def test_the_text_waits_for_the_locution_to_open():
    # le texte de Benjamin part quand sa locution apparaît dans sa copie
    benjamin = human("benjamin", at(0, 6, act(Action.TAKE_FLOOR)), at(0, 6, say("Bonjour.")))
    engine, pilot = table([benjamin], [llm("zorro")], latencies={"zorro": SLOW})
    pilot.run(until=4.0)
    assert shape(engine.transcript)[1] == ("locution", "benjamin", "Bonjour.")


# --- une action à une frontière déjà décidée


def alice_says_bonjour(stop_at=(1, 2)):
    # « Bonjour. » : B|onj|our. — 4 ticks avec l'ouverture ; frontières entre
    # mots : 1 et 4
    return human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say("Bonjour.")),
        at(*stop_at, act(Action.STOP_SPEAKING)),
    )


def test_a_gesture_at_a_natural_end_keeps_the_silence_that_follows():
    # Alice a fini ; Benjamin lève la main au milieu de « Bonjour. » : la
    # première frontière permise est la fin de la locution, déjà suivie de
    # son silence. L'insertion laisse la décision en place
    benjamin = human("benjamin", at(1, 2, act(Action.RAISE_HAND)))
    engine, pilot = table([alice_says_bonjour(), benjamin])
    pilot.run(until=2.0)
    locution = engine.transcript.event(1)
    assert locution.end == EventEnd(EndCause.STOP_SPEAKING, "alice")
    assert annotations(locution) == [(4, RAISE, "benjamin")]
    assert engine.transcript.event(2).type is EventType.SILENCE


def test_an_llm_cut_prevails_over_a_natural_end_not_yet_diffused():
    # Alice a fini ; Zorro prend la parole à la fin de sa locution : la fin
    # d'Alice, pas encore diffusée, est retirée (spec I.2)
    zorro = llm("zorro", segments=[("Bonsoir.", True)], actions=[(1, 4, Action.TAKE_FLOOR, {})])
    engine, pilot = table([alice_says_bonjour()], [zorro], latencies={"zorro": 0.5})
    pilot.run(until=3.0)
    assert engine.transcript.event(1).end == EventEnd(EndCause.TAKE_FLOOR, "zorro")
    assert shape(engine.transcript)[2] == ("locution", "zorro", "Bonsoir.")
    assert Op.REMOVE_END in kinds(zorro)


def test_a_human_cut_prevails_over_an_llm_cut_at_its_frontier():
    # Zorro prend la parole à 7, réglé d'avance ; Benjamin la prend au
    # présent (0, 7), avant que la fin du silence soit diffusée
    benjamin = human("benjamin", at(0, 7, act(Action.TAKE_FLOOR)))
    zorro = llm(
        "zorro", segments=[("Pardon, une question.", True)], actions=[(0, 7, Action.TAKE_FLOOR, {})]
    )
    engine, pilot = table([benjamin], [zorro], latencies={"zorro": 0.05})
    pilot.run(until=2.0)
    assert engine.transcript.event(0).end == EventEnd(EndCause.TAKE_FLOOR, "benjamin")
    assert speakers(engine) == ["benjamin"]
    # ce que Zorro a dit n'a jamais été diffusé
    assert all(op.data[0] != "zorro" for op in benjamin.received if op.kind is Op.ADD_LOCUTION)


def test_a_human_replaces_his_own_cut_at_the_same_frontier():
    # Alice prend la parole, puis commence un aparté au même présent : la plus
    # récente des deux coupures l'emporte
    alice = human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, act(Action.ASIDE_START, participants=["alice"])),
    )
    engine, pilot = table([alice])
    pilot.run(until=1.0)
    assert engine.transcript.event(0).end == EventEnd(EndCause.ASIDE_START, "alice")
    assert engine.transcript.event(1).type is EventType.ASIDE_START
    assert speakers(engine) == []


def test_starting_a_silence_never_prevails_over_a_decision():
    # Zorro termine sa locution (dernier segment), puis, sur le lot qui
    # contient sa fin, commence un silence à la même frontière : la fin
    # naturelle reste
    zorro = llm(
        "zorro",
        segments=[("Oui.", True)],
        actions=[(0, 4, Action.TAKE_FLOOR, {}), (1, 3, Action.START_SILENCE, {})],
    )
    engine, pilot = table([human("benjamin")], [zorro])
    pilot.run(until=2.0)
    assert shape(engine.transcript)[1] == ("locution", "zorro", "Oui.")
    assert engine.transcript.event(1).end == EventEnd(EndCause.STOP_SPEAKING, "zorro")
    assert engine.transcript.event(2).type is EventType.SILENCE


# --- les absents d'un aparté


def test_an_absent_cannot_take_the_floor_but_his_gesture_waits(caplog):
    # Benjamin, absent, demande la parole et lève la main dès qu'il voit
    # l'aparté commencer (sa copie n'a pas le silence de l'aparté) : la prise
    # de parole est refusée ; la main est inscrite à la première frontière
    # après l'aparté
    alice = human(
        "alice",
        at(0, 4, act(Action.ASIDE_START, participants=["alice"])),
        at(2, 6, act(Action.ASIDE_END)),
    )
    benjamin = human(
        "benjamin", at(1, 1, act(Action.TAKE_FLOOR)), at(1, 1, act(Action.RAISE_HAND))
    )
    engine, pilot = table([alice, benjamin], [llm("zorro")])
    with caplog.at_level(logging.WARNING, logger="jidar.engine.engine"):
        pilot.run(until=3.0)
    assert "gelé" in caplog.text
    assert [e.type for e in engine.transcript.events][1:5] == [
        EventType.ASIDE_START,
        EventType.SILENCE,
        EventType.ASIDE_END,
        EventType.SILENCE,
    ]
    assert engine.transcript.event(2).annotations == {}
    assert annotations(engine.transcript.event(4)) == [(1, RAISE, "benjamin")]
    assert speakers(engine) == []
