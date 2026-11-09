"""L'état déclaré des humains (spec II.1) : inscription à la première
frontière permise, réinscription après une coupure, retrait d'un geste
annulé avant d'être entendu."""

import logging

from jidar.transcript import AnnotationType
from test_jidar.test_engine.helpers import Action, Op, act, at, human, llm, say, shape, table

# Ant|ic|onst|it|ut|ionn|ell|em|ent| p|arl|ant,| ou|i. — frontières entre
# mots : 9, 12, 14
LONG_WORD = "Anticonstitutionnellement parlant, oui."
CUT_AT_7 = "Anticonstitutionnell"
RAISE, LOWER = AnnotationType.HAND_RAISE, AnnotationType.HAND_LOWER


def alice_says_the_long_word(*steps):
    return human(
        "alice",
        at(0, 3, act(Action.TAKE_FLOOR)),
        at(0, 3, say(LONG_WORD)),
        at(1, 14, act(Action.STOP_SPEAKING)),
        *steps,
    )


def annotations(event):
    """Les annotations d'un événement : (frontière, type, auteur)."""
    return [
        (tick + 1, annotation.type, annotation.author)
        for tick, items in event.annotations.items()
        for annotation in items
    ]


def received_annotations(participant):
    return [op.data[0] for op in participant.received if op.kind is Op.ADD_ANNOTATION]


def test_a_gesture_is_inscribed_at_the_next_word_boundary():
    alice = alice_says_the_long_word()
    benjamin = human("benjamin", at(1, 4, act(Action.RAISE_HAND)))
    engine, pilot = table([alice, benjamin], [llm("zorro")])
    pilot.run(until=4.0)
    assert annotations(engine.transcript.event(1)) == [(9, RAISE, "benjamin")]


def test_a_gesture_joins_an_anticipated_llm_floor_at_the_same_frontier():
    # premier cas : Zorro a déjà pris la parole à 7, par anticipation, quand
    # Benjamin lève la main au tick 4 ; la première frontière permise est
    # alors 7, la fin de la locution coupée. La prise de parole tient, et la
    # locution de Zorro est régénérée pour qu'il lise la main levée.
    alice = alice_says_the_long_word()
    benjamin = human("benjamin", at(1, 4, act(Action.RAISE_HAND)))
    zorro = llm(
        "zorro",
        segments=[("Pardon.", True), ("Oui, Benjamin ?", True)],
        actions=[(1, 7, Action.TAKE_FLOOR, {})],
    )
    engine, pilot = table([alice, benjamin], [zorro])
    pilot.run(until=5.0)
    assert shape(engine.transcript)[1:3] == [
        ("locution", "alice", CUT_AT_7),
        ("locution", "zorro", "Oui, Benjamin ?"),
    ]
    assert annotations(engine.transcript.event(1)) == [(7, RAISE, "benjamin")]
    assert zorro.generates == 2


def test_a_gesture_is_reinscribed_at_an_earlier_llm_cut():
    # second cas : Benjamin lève la main au tick 4, inscrite à 9, pendant
    # que Zorro répond sur le lot ]5, 10] ; Zorro prend la parole à 7. La
    # coupure jette l'inscription, qui est refaite à 7.
    alice = alice_says_the_long_word()
    benjamin = human("benjamin", at(1, 4, act(Action.RAISE_HAND)))
    zorro = llm("zorro", segments=[("Pardon.", True)], actions=[(1, 7, Action.TAKE_FLOOR, {})])
    engine, pilot = table([alice, benjamin], [zorro], latencies={"zorro": 1.0})
    pilot.run(until=8.0)
    assert shape(engine.transcript)[1:3] == [
        ("locution", "alice", CUT_AT_7),
        ("locution", "zorro", "Pardon."),
    ]
    assert annotations(engine.transcript.event(1)) == [(7, RAISE, "benjamin")]
    assert received_annotations(benjamin) == [RAISE]
    # le lot n'est pas reposé : raccourci à 9, sa réponse restait valable
    assert zorro.asks.count((1, 5, 10)) == 1
    assert zorro.generates == 1


def test_a_gesture_undone_before_it_is_heard_leaves_no_trace():
    alice = alice_says_the_long_word()
    benjamin = human(
        "benjamin", at(1, 4, act(Action.RAISE_HAND)), at(1, 6, act(Action.LOWER_HAND))
    )
    zorro = llm("zorro")
    engine, pilot = table([alice, benjamin], [zorro])
    pilot.run(until=4.0)
    assert engine.transcript.event(1).annotations == {}
    assert engine.transcript.event(1).text == LONG_WORD
    kinds = [op.kind for op in zorro.received]
    assert kinds.index(Op.ADD_ANNOTATION) < kinds.index(Op.REMOVE_ANNOTATION)
    assert received_annotations(alice) == received_annotations(benjamin) == []


def test_a_gesture_undone_after_it_is_heard_is_inscribed_in_turn():
    alice = alice_says_the_long_word()
    benjamin = human(
        "benjamin", at(1, 4, act(Action.RAISE_HAND)), at(1, 10, act(Action.LOWER_HAND))
    )
    engine, pilot = table([alice, benjamin], [llm("zorro")])
    pilot.run(until=4.0)
    assert annotations(engine.transcript.event(1)) == [
        (9, RAISE, "benjamin"),
        (12, LOWER, "benjamin"),
    ]
    assert received_annotations(alice) == [RAISE, LOWER]


def test_a_gesture_is_reinscribed_when_a_human_takes_the_floor():
    # Charlie prend la parole au tick 6, avant la frontière 9 où la main de
    # Benjamin était inscrite : elle est réinscrite à 6, au présent, et
    # aussitôt reçue par les humains
    alice = alice_says_the_long_word()
    benjamin = human("benjamin", at(1, 4, act(Action.RAISE_HAND)))
    charlie = human("charlie", at(1, 6, act(Action.TAKE_FLOOR)), at(1, 6, say("Attendez.")))
    engine, pilot = table([alice, benjamin, charlie])
    pilot.run(until=4.0)
    assert shape(engine.transcript)[1:3] == [
        ("locution", "alice", "Anticonstitutionn"),
        ("locution", "charlie", "Attendez."),
    ]
    assert annotations(engine.transcript.event(1)) == [(6, RAISE, "benjamin")]
    assert received_annotations(charlie) == [RAISE]


def test_a_gesture_is_validated_against_the_declared_state(caplog):
    # la main de Benjamin n'est pas encore inscrite au transcript quand il
    # tente de la lever une seconde fois
    alice = alice_says_the_long_word()
    benjamin = human(
        "benjamin", at(1, 4, act(Action.RAISE_HAND)), at(1, 5, act(Action.RAISE_HAND))
    )
    engine, pilot = table([alice, benjamin])
    with caplog.at_level(logging.WARNING, logger="jidar.engine.engine"):
        pilot.run(until=4.0)
    assert annotations(engine.transcript.event(1)) == [(9, RAISE, "benjamin")]
    assert "la main est déjà levée" in caplog.text


def test_an_aside_request_follows_the_same_rule():
    alice = alice_says_the_long_word()
    benjamin = human(
        "benjamin",
        at(1, 4, act(Action.REQUEST_ASIDE)),
        at(1, 6, act(Action.CANCEL_ASIDE_REQUEST)),
        at(1, 10, act(Action.REQUEST_ASIDE)),
    )
    engine, pilot = table([alice, benjamin])
    pilot.run(until=4.0)
    assert annotations(engine.transcript.event(1)) == [
        (12, AnnotationType.ASIDE_REQUEST, "benjamin")
    ]
    assert engine.transcript.event(1).annotations[11][0].visibility == {"alice", "benjamin"}


def test_a_gesture_after_a_human_floor_falls_inside_the_new_locution():
    # Charlie prend la parole au présent (1, 6) et son texte arrive : sa
    # locution commence au présent, qui est nommé à son début (2, 0).
    # Benjamin lève la main au même instant : la première frontière permise
    # est la fin du premier mot de Charlie ; sa locution n'est pas dépilée.
    alice = alice_says_the_long_word()
    charlie = human("charlie", at(1, 6, act(Action.TAKE_FLOOR)), at(1, 6, say("Attendez.")))
    benjamin = human("benjamin", at(1, 6, act(Action.RAISE_HAND)))
    engine, pilot = table([alice, charlie, benjamin], [llm("zorro")])
    pilot.run(until=4.0)
    assert shape(engine.transcript)[1:3] == [
        ("locution", "alice", "Anticonstitutionn"),
        ("locution", "charlie", "Attendez."),
    ]
    assert engine.transcript.event(1).annotations == {}
    assert annotations(engine.transcript.event(2)) == [(3, RAISE, "benjamin")]
    speakers = [op.data[0] for op in alice.received if op.kind is Op.ADD_LOCUTION]
    assert speakers == ["alice", "charlie"]
