"""L'état déclaré des humains (spec II.1) : inscription à la première
frontière permise, réinscription après une coupure, retrait d'un geste
annulé avant d'être entendu."""


from jidar.protocol import Outcome, RejectReason
from jidar.transcript import AnnotationType
from test_jidar.test_engine.helpers import (
    Action,
    Op,
    act,
    annotations,
    at,
    human,
    llm,
    say,
    shape,
    table,
)

# Ant|ic|onst|it|ut|ionn|ell|em|ent| p|arl|ant,| ou|i. — frontières entre
# mots : 9, 12, 14
LONG_WORD = "Anticonstitutionnellement parlant, oui."
CUT_AT_7 = "Anticonstitutionnell"
RAISE, LOWER = AnnotationType.HAND_RAISE, AnnotationType.HAND_LOWER


def alice_says_the_long_word(*steps):
    return human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say(LONG_WORD)),
        at(1, 15, act(Action.STOP_SPEAKING)),
        *steps,
    )


def received_annotations(participant):
    return [op.data[0] for op in participant.received if op.kind is Op.ADD_ANNOTATION]


def test_a_gesture_is_inscribed_at_the_next_word_boundary():
    alice = alice_says_the_long_word()
    benjamin = human("benjamin", at(1, 5, act(Action.RAISE_HAND)))
    engine, pilot = table([alice, benjamin], [llm("zorro")])
    pilot.run(until=4.0)
    assert annotations(engine.transcript.event(1)) == [(10, RAISE, "benjamin")]


def test_a_gesture_joins_an_anticipated_llm_floor_at_the_same_frontier():
    # premier cas : Zorro a déjà pris la parole à 7, par anticipation, quand
    # Benjamin lève la main au tick 4 ; la première frontière permise est
    # alors 7, la fin de la locution coupée. La prise de parole tient, et la
    # locution de Zorro est régénérée pour qu'il lise la main levée.
    alice = alice_says_the_long_word()
    benjamin = human("benjamin", at(1, 5, act(Action.RAISE_HAND)))
    zorro = llm(
        "zorro",
        segments=[("Pardon.", True), ("Oui, Benjamin ?", True)],
        actions=[(1, 8, Action.TAKE_FLOOR, {})],
    )
    engine, pilot = table([alice, benjamin], [zorro])
    pilot.run(until=5.0)
    assert shape(engine.transcript)[1:3] == [
        ("locution", "alice", CUT_AT_7),
        ("locution", "zorro", "Oui, Benjamin ?"),
    ]
    assert annotations(engine.transcript.event(1)) == [(8, RAISE, "benjamin")]
    assert zorro.generates == 2


def test_a_gesture_is_reinscribed_at_an_earlier_llm_cut():
    # second cas : Benjamin lève la main au tick 4, inscrite à 9, pendant
    # que Zorro répond sur le lot ]6, 11] ; Zorro prend la parole à 7. La
    # coupure jette l'inscription, qui est refaite à 7.
    alice = alice_says_the_long_word()
    benjamin = human("benjamin", at(1, 5, act(Action.RAISE_HAND)))
    zorro = llm("zorro", segments=[("Pardon.", True)], actions=[(1, 8, Action.TAKE_FLOOR, {})])
    engine, pilot = table([alice, benjamin], [zorro], latencies={"zorro": 1.0})
    pilot.run(until=8.0)
    assert shape(engine.transcript)[1:3] == [
        ("locution", "alice", CUT_AT_7),
        ("locution", "zorro", "Pardon."),
    ]
    assert annotations(engine.transcript.event(1)) == [(8, RAISE, "benjamin")]
    assert received_annotations(benjamin) == [RAISE]
    # le lot n'est pas reposé : raccourci à 9, sa réponse restait valable
    assert zorro.asks.count((1, 6, 11)) == 1
    assert zorro.generates == 1


def test_a_gesture_undone_before_it_is_heard_leaves_no_trace():
    alice = alice_says_the_long_word()
    benjamin = human(
        "benjamin", at(1, 5, act(Action.RAISE_HAND)), at(1, 7, act(Action.LOWER_HAND))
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
        "benjamin", at(1, 5, act(Action.RAISE_HAND)), at(1, 11, act(Action.LOWER_HAND))
    )
    engine, pilot = table([alice, benjamin], [llm("zorro")])
    pilot.run(until=4.0)
    assert annotations(engine.transcript.event(1)) == [
        (10, RAISE, "benjamin"),
        (13, LOWER, "benjamin"),
    ]
    assert received_annotations(alice) == [RAISE, LOWER]


def test_a_gesture_is_reinscribed_when_a_human_takes_the_floor():
    # Charlie prend la parole au tick 6, avant la frontière 9 où la main de
    # Benjamin était inscrite : elle est réinscrite à 6, au présent, et
    # aussitôt reçue par les humains
    alice = alice_says_the_long_word()
    benjamin = human("benjamin", at(1, 5, act(Action.RAISE_HAND)))
    charlie = human("charlie", at(1, 7, act(Action.TAKE_FLOOR)), at(1, 7, say("Attendez.")))
    engine, pilot = table([alice, benjamin, charlie])
    pilot.run(until=4.0)
    assert shape(engine.transcript)[1:3] == [
        ("locution", "alice", "Anticonstitutionn"),
        ("locution", "charlie", "Attendez."),
    ]
    assert annotations(engine.transcript.event(1)) == [(7, RAISE, "benjamin")]
    assert received_annotations(charlie) == [RAISE]


def test_a_gesture_is_validated_against_the_declared_state():
    # la main de Benjamin n'est pas encore inscrite au transcript quand il
    # tente de la lever une seconde fois
    alice = alice_says_the_long_word()
    benjamin = human(
        "benjamin", at(1, 5, act(Action.RAISE_HAND)), at(1, 6, act(Action.RAISE_HAND))
    )
    engine, pilot = table([alice, benjamin])
    pilot.run(until=4.0)
    assert annotations(engine.transcript.event(1)) == [(10, RAISE, "benjamin")]
    refused = [reply for reply in benjamin.replies if reply.outcome is Outcome.REJECTED]
    assert [(r.request, r.reason, r.detail) for r in refused] == [
        (2, RejectReason.ALREADY_SET, "la main est déjà levée")
    ]


def test_an_aside_request_follows_the_same_rule():
    alice = alice_says_the_long_word()
    benjamin = human(
        "benjamin",
        at(1, 5, act(Action.REQUEST_ASIDE)),
        at(1, 7, act(Action.CANCEL_ASIDE_REQUEST)),
        at(1, 11, act(Action.REQUEST_ASIDE)),
    )
    engine, pilot = table([alice, benjamin])
    pilot.run(until=4.0)
    assert annotations(engine.transcript.event(1)) == [
        (13, AnnotationType.ASIDE_REQUEST, "benjamin")
    ]
    assert engine.transcript.event(1).annotations[12][0].visibility == {"alice", "benjamin"}


def test_a_gesture_after_a_human_floor_falls_inside_the_new_locution():
    # Charlie prend la parole et Benjamin lève la main pendant le même tick :
    # la prise de parole de Charlie, traitée la première, clôt la frontière
    # (1, 7) ; le geste de Benjamin est traité à la suivante, la frontière 1
    # de la locution de Charlie (spec II.5).
    alice = alice_says_the_long_word()
    charlie = human("charlie", at(1, 7, act(Action.TAKE_FLOOR)), at(1, 7, say("Attendez.")))
    benjamin = human("benjamin", at(1, 7, act(Action.RAISE_HAND)))
    engine, pilot = table([alice, charlie, benjamin], [llm("zorro")])
    pilot.run(until=4.0)
    assert shape(engine.transcript)[1:3] == [
        ("locution", "alice", "Anticonstitutionn"),
        ("locution", "charlie", "Attendez."),
    ]
    assert engine.transcript.event(1).annotations == {}
    assert annotations(engine.transcript.event(2)) == [(1, RAISE, "benjamin")]
    speakers = [op.data[0] for op in alice.received if op.kind is Op.ADD_LOCUTION]
    assert speakers == ["alice", "charlie"]


# --- un geste qui ne change rien ne remet rien en cause (spec I.3)

GREETING = "Bonjour, comment allez-vous aujourd'hui mes amis ?"


def test_a_gesture_undone_in_the_same_tick_keeps_the_anticipated_future():
    # Zorro prend la parole à 7, par anticipation ; Benjamin lève puis baisse
    # la main pendant le même tick : rien n'est inscrit, la coupure de Zorro
    # et sa locution générée restent
    alice = human("alice", at(0, 4, act(Action.TAKE_FLOOR)), at(0, 4, say(GREETING)))
    benjamin = human("benjamin", at(1, 2, act(Action.RAISE_HAND)), at(1, 2, act(Action.LOWER_HAND)))
    zorro = llm("zorro", segments=[("Pardon.", True)], actions=[(1, 7, Action.TAKE_FLOOR, {})])
    engine, pilot = table([alice, benjamin], [zorro])
    pilot.run(until=4.0)
    assert ("locution", "zorro", "Pardon.") in shape(engine.transcript)
    assert zorro.generates == 1


def aside_with_zorro(charlie_steps, zorro_actions):
    alice = human("alice", at(0, 4, act(Action.ASIDE_START, participants=["alice", "zorro"])))
    charlie = human("charlie", *charlie_steps)
    zorro = llm("zorro", segments=[("Psst, ici.", True)], actions=zorro_actions)
    engine, pilot = table([alice, charlie], [zorro])
    pilot.run(until=4.0)
    return engine, charlie, zorro


def test_an_absent_gesture_leaves_the_aside_untouched():
    # Charlie, absent, lève la main pendant l'aparté : rien n'est inscrit
    # tant qu'il est gelé, et la prise de parole de Zorro, anticipée dans le
    # silence de l'aparté, reste
    engine, charlie, zorro = aside_with_zorro(
        [at(1, 0, act(Action.RAISE_HAND))], [(2, 7, Action.TAKE_FLOOR, {})]
    )
    assert ("locution", "zorro", "Psst, ici.") in shape(engine.transcript)
    assert zorro.generates == 1
    assert all(annotations(event) == [] for event in engine.transcript.events)
    assert [r.outcome for r in charlie.replies] == [Outcome.ACCEPTED]


def test_an_absent_gesture_is_inscribed_after_an_aside_end_already_known():
    # le MJ Alice (LLM) mène un court aparté avec Zorro, dont la fin est déjà
    # inscrite quand Charlie, absent, lève la main : sa main est inscrite à
    # la frontière 1 du silence qui suit la fin de l'aparté
    alice = llm(
        "alice",
        actions=[
            (0, 4, Action.ASIDE_START, {"participants": ["alice", "zorro"]}),
            (2, 3, Action.ASIDE_END, {}),
        ],
    )
    charlie = human("charlie", at(1, 0, act(Action.RAISE_HAND)))
    engine, pilot = table([charlie], [alice, llm("zorro")])
    pilot.run(until=3.0)
    events = engine.transcript.events
    assert [e.type.value for e in events[:5]] == [
        "silence",
        "aside_start",
        "silence",
        "aside_end",
        "silence",
    ]
    assert annotations(events[4]) == [(1, RAISE, "charlie")]
    assert all(annotations(event) == [] for event in events[:4])
