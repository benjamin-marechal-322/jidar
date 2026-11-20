"""Les apartés dans le moteur (spec I.8, conception 4.2 à 4.4) : des
coupures du MJ, un aparté qui commence et finit sans locuteur, des absents
gelés."""


from jidar.protocol import Outcome, RejectReason
from jidar.transcript import EndCause, EventEnd, EventType, render_view
from test_jidar.test_engine.helpers import (
    Action,
    Op,
    act,
    at,
    human,
    llm,
    outcomes,
    say,
    shape,
    table,
)

# Ant|ic|onst|it|ut|ionn|ell|em|ent| p|arl|ant,| ou|i.
LONG_WORD = "Anticonstitutionnellement parlant, oui."
MEMBERS = frozenset({"alice", "zorro"})


def benjamin_speaks(*steps):
    return human(
        "benjamin",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say(LONG_WORD)),
        *steps,
    )


def types(engine):
    return [event.type for event in engine.transcript.events]


def test_a_human_game_master_starts_an_aside_at_the_present_and_ends_it():
    # Alice déclenche un aparté avec Zorro au milieu d'un mot de Benjamin :
    # la locution est coupée au présent ; l'aparté commence sans locuteur
    benjamin = benjamin_speaks()
    alice = human(
        "alice",
        at(1, 5, act(Action.ASIDE_START, participants=["alice", "zorro"])),
        at(3, 4, act(Action.TAKE_FLOOR)),
        at(3, 4, say("Zorro, couvre-toi.")),
        at(4, 3, act(Action.STOP_SPEAKING)),
        at(5, 4, act(Action.ASIDE_END)),
    )
    charlie = human("charlie")
    zorro, yoko = llm("zorro"), llm("yoko")
    engine, pilot = table([alice, benjamin, charlie], [zorro, yoko])
    pilot.run(until=6.0)
    transcript = engine.transcript
    assert types(engine)[:8] == [
        EventType.SILENCE,
        EventType.LOCUTION,  # Benjamin, coupé
        EventType.ASIDE_START,
        EventType.SILENCE,  # sans locuteur, membres seuls
        EventType.LOCUTION,  # Alice, membres seuls
        EventType.SILENCE,
        EventType.ASIDE_END,
        EventType.SILENCE,  # de nouveau pour tous
    ]
    assert transcript.event(1).text == "Anticonstit"
    assert transcript.event(1).end == EventEnd(EndCause.ASIDE_START, "alice")
    assert transcript.event(3).visibility == MEMBERS
    assert transcript.event(4).visibility == MEMBERS
    assert transcript.event(5).end == EventEnd(EndCause.ASIDE_END, "alice")
    assert transcript.event(7).visibility == transcript.all_participant_ids
    # les absents gelés ne sont pas interrogés sur le contenu de l'aparté
    assert all(ask[0] not in (3, 4, 5) for ask in yoko.asks)
    assert any(ask[0] == 4 for ask in zorro.asks)
    # ce que voit un absent : le début et la fin de l'aparté
    view = render_view(charlie.replica, "charlie").split("\n")
    assert view[1:4] == [
        "[Benjamin parle] Anticonstit [MJ Alice commence un aparté]",
        "[Aparté : MJ Alice, Zorro]",
        "[Fin d'aparté]",
    ]
    assert "[MJ Alice parle] Zorro, couvre-toi." in render_view(zorro.replica, "zorro")


def test_an_llm_game_master_starts_an_aside_in_the_middle_of_a_word():
    benjamin = benjamin_speaks()
    alice = llm("alice", actions=[(1, 3, Action.ASIDE_START, {"participants": ["alice"]})])
    engine, pilot = table([benjamin], [alice])
    pilot.run(until=3.0)
    assert shape(engine.transcript)[1] == ("locution", "benjamin", "Antic")
    assert engine.transcript.event(1).end == EventEnd(EndCause.ASIDE_START, "alice")
    assert engine.transcript.event(2).type is EventType.ASIDE_START
    assert engine.transcript.event(3).visibility == {"alice"}


def test_absents_are_frozen():
    alice = human(
        "alice",
        at(0, 4, act(Action.ASIDE_START, participants=["alice", "zorro"])),
    )
    # Benjamin, absent, agit juste après le début de l'aparté
    benjamin = human(
        "benjamin", at(1, 1, act(Action.TAKE_FLOOR)), at(1, 1, act(Action.RAISE_HAND))
    )
    engine, pilot = table([alice, benjamin], [llm("zorro")])
    pilot.run(until=2.0)
    assert types(engine)[:3] == [EventType.SILENCE, EventType.ASIDE_START, EventType.SILENCE]
    assert benjamin.floors == 0
    assert engine.transcript.event(2).annotations == {}
    # la prise de parole est refusée ; la main levée est recevable, et attend
    assert outcomes(benjamin) == [
        (1, Outcome.REJECTED, RejectReason.FROZEN),
        (2, Outcome.ACCEPTED, None),
    ]


def test_absents_discover_hand_changes_at_the_end_of_the_aside():
    # Zorro lève la main pendant l'aparté : Charlie, absent, l'apprend juste
    # avant la fin de l'aparté
    alice = human(
        "alice",
        at(0, 4, act(Action.ASIDE_START, participants=["alice", "zorro"])),
        at(2, 9, act(Action.ASIDE_END)),
    )
    charlie = human("charlie")
    zorro = llm("zorro", actions=[(2, 6, Action.RAISE_HAND, {})])
    engine, pilot = table([alice, charlie], [zorro])
    pilot.run(until=3.0)
    view = render_view(charlie.replica, "charlie").split("\n")
    assert view[1:3] == ["[Aparté : MJ Alice, Zorro]", "[Zorro lève la main] [Fin d'aparté]"]


def test_a_joiner_alone_receives_the_hands_carried_by_its_arrival():
    alice = human(
        "alice",
        at(0, 4, act(Action.ASIDE_START, participants=["alice", "zorro"])),
        at(2, 7, act(Action.ASIDE_ADD, participant="benjamin")),
    )
    benjamin, charlie = human("benjamin"), human("charlie")
    zorro = llm("zorro", actions=[(2, 6, Action.RAISE_HAND, {})])
    engine, pilot = table([alice, benjamin, charlie], [zorro])
    pilot.run(until=2.0)
    assert engine.transcript.event(3).type is EventType.ASIDE_ADD_PARTICIPANT

    def arrival(participant):
        ops = [op for op in participant.received if op.kind is Op.ADD_EVENT]
        return next(op.data[2] for op in ops if op.data[0] is EventType.ASIDE_ADD_PARTICIPANT)

    assert arrival(benjamin) == {"participant": "benjamin", "hands_raised": ["zorro"]}
    assert arrival(charlie) == {"participant": "benjamin"}
    assert "[Zorro lève la main] [Benjamin rejoint l'aparté]" in render_view(
        benjamin.replica, "benjamin"
    )


def test_changing_the_composition_cuts_the_locution_in_progress():
    # Zorro parle dans l'aparté quand Alice y ajoute Benjamin
    alice = human(
        "alice",
        at(0, 4, act(Action.ASIDE_START, participants=["alice", "zorro"])),
        at(3, 4, act(Action.ASIDE_ADD, participant="benjamin")),
    )
    zorro = llm(
        "zorro",
        segments=[("Je garde un secret.", True)],
        actions=[(2, 3, Action.TAKE_FLOOR, {})],
    )
    engine, pilot = table([alice, human("benjamin")], [zorro])
    pilot.run(until=3.0)
    assert shape(engine.transcript)[3] == ("locution", "zorro", "Je g")
    assert engine.transcript.event(3).end == EventEnd(EndCause.ASIDE_ADD, "alice")
    assert engine.transcript.event(4).type is EventType.ASIDE_ADD_PARTICIPANT
    assert engine.transcript.event(5).visibility == {"alice", "zorro", "benjamin"}


def test_human_cuts_of_the_same_tick_are_taken_in_turn():
    # pas d'arbitrage entre humains (spec I.6) : la première coupure clôt la
    # frontière, la seconde est traitée à la suivante
    def play(first_alice):
        alice = human("alice", at(0, 4, act(Action.ASIDE_START, participants=["alice"])))
        benjamin = human("benjamin", at(0, 4, act(Action.TAKE_FLOOR)))
        engine, pilot = table([alice, benjamin] if first_alice else [benjamin, alice])
        pilot.run(until=1.0)
        return engine

    # l'aparté d'abord : Benjamin, absent, ne peut plus prendre la parole
    engine = play(first_alice=True)
    assert types(engine)[1:3] == [EventType.ASIDE_START, EventType.SILENCE]
    assert engine.transcript.event(2).end is None
    # Benjamin d'abord : l'aparté coupe sa locution à sa frontière 1
    engine = play(first_alice=False)
    assert shape(engine.transcript)[1] == ("locution", "benjamin", "")
    assert engine.transcript.event(1).end == EventEnd(EndCause.ASIDE_START, "alice")
    assert engine.transcript.event(2).type is EventType.ASIDE_START


class _NeverAnticipate:
    def should_produce(self, transcript, anticipation):
        return False


def test_an_aside_event_is_followed_by_a_silence_whatever_the_policy():
    # le silence qui suit un événement d'aparté est la structure de
    # l'aparté, pas de l'anticipation ; un geste peut s'y inscrire
    alice = human(
        "alice",
        at(0, 4, act(Action.ASIDE_START, participants=["alice"])),
        at(1, 1, act(Action.RAISE_HAND)),
    )
    engine, pilot = table([alice], anticipation=_NeverAnticipate())
    pilot.run(until=2.0)
    assert types(engine)[:3] == [EventType.SILENCE, EventType.ASIDE_START, EventType.SILENCE]
    assert engine.transcript.event(2).annotations
