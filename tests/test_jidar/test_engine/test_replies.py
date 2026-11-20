"""Le retour à l'interface (spec II.5, conception 3.4) : les messages
numérotés, et les réponses du moteur — recevable, irrecevable, achevée."""

from jidar.engine import Engine, EngineConfig, MessagesReceived, SendToReactive, WaitElapsed
from jidar.protocol import (
    CompletionResult,
    EngineMessageType,
    Outcome,
    ParticipantMessage,
    RejectReason,
    TextTicks,
)
from test_jidar.test_engine.helpers import (
    PEOPLE,
    Action,
    act,
    at,
    human,
    llm,
    outcomes,
    say,
    table,
)

DONE, NO_EFFECT = CompletionResult.DONE, CompletionResult.NO_EFFECT
ACCEPTED, REJECTED, COMPLETED = Outcome.ACCEPTED, Outcome.REJECTED, Outcome.COMPLETED


def completions(participant) -> dict[int, object]:
    """L'achèvement de chaque requête du participant, par numéro."""
    return {r.request: r.completion for r in participant.replies if r.completion}


# --- les numéros


def engine_alone():
    engine = Engine(PEOPLE, reactive_ids=["benjamin"], config=EngineConfig())
    engine.start()
    return engine


def sent_to_benjamin(commands):
    return [c.message for c in commands if isinstance(c, SendToReactive)]


def numbered(message, seq):
    return ParticipantMessage(message.type, message.data, seq)


def test_a_message_without_a_valid_number_gets_an_error():
    engine = engine_alone()
    commands = engine.handle(MessagesReceived((("benjamin", act(Action.RAISE_HAND)),)))
    [error] = sent_to_benjamin(commands)
    assert error.type is EngineMessageType.ERROR
    assert error.data.seq is None


def test_messages_are_taken_in_order_and_a_duplicate_gets_the_same_replies():
    engine = engine_alone()
    raise_hand, lower_hand = act(Action.RAISE_HAND), act(Action.LOWER_HAND)
    # le n° 2 arrive en avance : mis de côté, rien n'est répondu
    commands = engine.handle(MessagesReceived((("benjamin", numbered(lower_hand, 2)),)))
    assert sent_to_benjamin(commands) == []
    # le n° 1 arrive : les deux sont traités, dans l'ordre, à la fin du tick
    engine.handle(MessagesReceived((("benjamin", numbered(raise_hand, 1)),)))
    commands = engine.handle(WaitElapsed(engine._wait))
    replies = [m for m in sent_to_benjamin(commands) if m.type is EngineMessageType.REPLY]
    assert [(m.data.request, m.data.outcome) for m in replies] == [
        (1, ACCEPTED),
        (2, ACCEPTED),
        (1, COMPLETED),
        (2, COMPLETED),
    ]
    # un doublon du n° 1 : ses réponses, renvoyées telles quelles
    commands = engine.handle(MessagesReceived((("benjamin", numbered(raise_hand, 1)),)))
    assert sent_to_benjamin(commands) == [replies[0], replies[2]]


def test_engine_messages_are_numbered_without_gap():
    benjamin = human("benjamin")
    engine, pilot = table([benjamin])
    pilot.run(until=1.0)
    seqs = [c.message.seq for _, c in pilot.commands if isinstance(c, SendToReactive)]
    assert seqs == list(range(1, len(seqs) + 1))


# --- recevable ou irrecevable


def test_malformed_and_invalid_requests_are_rejected():
    benjamin = human(
        "benjamin",
        at(0, 4, act(Action.RAISE_HAND, oops=True)),
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say("   ")),
        at(0, 4, act(Action.ASIDE_START, participants=["benjamin"])),
    )
    engine, pilot = table([benjamin])
    pilot.run(until=2.0)
    refused = [(r.request, r.reason) for r in benjamin.replies if r.outcome is REJECTED]
    assert refused == [
        (1, RejectReason.MALFORMED),
        (3, RejectReason.ALREADY_SPEAKING),
        (4, RejectReason.INVALID_TEXT),
        (5, RejectReason.GAME_MASTER_ONLY),
    ]


# --- achevée


def test_a_floor_and_a_whole_text_are_completed():
    alice = human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say("Bonjour.")),
        at(1, 4, act(Action.STOP_SPEAKING)),
    )
    engine, pilot = table([alice])
    pilot.run(until=2.0)
    assert outcomes(alice) == [
        (1, ACCEPTED, None),
        (1, COMPLETED, DONE),
        (2, ACCEPTED, None),
        (2, COMPLETED, DONE),
        (3, ACCEPTED, None),
        (3, COMPLETED, DONE),
    ]
    assert completions(alice)[2].ticks == TextTicks(3, 0, 3)


def test_a_cut_text_and_a_preempted_end():
    # Alice transmet tout, et sa fin de parole ; Benjamin la coupe à 4 :
    # son texte est diffusé en partie, sa fin de parole est sans effet
    alice = human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say("Bonjour, comment allez-vous ?")),
        at(1, 1, act(Action.STOP_SPEAKING)),
    )
    benjamin = human("benjamin", at(1, 4, act(Action.TAKE_FLOOR)))
    engine, pilot = table([alice, benjamin])
    pilot.run(until=3.0)
    done = completions(alice)
    assert done[2].ticks == TextTicks(3, 7, 10)
    assert done[3].result is NO_EFFECT


def test_text_kept_behind_a_cut_then_dropped():
    # Zorro coupe Alice à 7, par anticipation ; ce qu'Alice transmet ensuite
    # est gardé, puis jeté quand la coupure est diffusée
    alice = human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say("Bonjour, comment allez-vous")),
        at(1, 3, say("aujourd'hui ?")),
    )
    zorro = llm("zorro", segments=[("Pardon.", True)], actions=[(1, 7, Action.TAKE_FLOOR, {})])
    engine, pilot = table([alice], [zorro])
    pilot.run(until=3.0)
    done = completions(alice)
    assert done[2].ticks == TextTicks(6, 3, 9)
    assert done[3].ticks.diffused == 0 and done[3].ticks.discarded == done[3].ticks.total


def test_a_gesture_is_inscribed_or_cancelled():
    benjamin = human(
        "benjamin",
        at(0, 4, act(Action.RAISE_HAND)),
        at(0, 4, act(Action.LOWER_HAND)),
        at(0, 6, act(Action.RAISE_HAND)),
    )
    engine, pilot = table([benjamin])
    pilot.run(until=1.5)
    done = completions(benjamin)
    assert (done[1].result, done[1].cancelled_by) == (CompletionResult.CANCELLED, 2)
    assert done[2].result is NO_EFFECT
    assert done[3].result is CompletionResult.INSCRIBED


def test_taking_the_floor_back_completes_at_once():
    alice = human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say("Bonjour, comment allez-vous ?")),
        at(1, 2, act(Action.STOP_SPEAKING)),
        at(1, 3, act(Action.TAKE_FLOOR)),
    )
    engine, pilot = table([alice])
    pilot.run(until=3.0)
    assert (4, ACCEPTED, None) in outcomes(alice)
    done = completions(alice)
    assert done[4].result is DONE
    assert done[3].result is NO_EFFECT


def test_a_deferred_cut_is_answered_when_examined_again():
    # le MJ LLM déclenche un aparté sans Charlie à la frontière où Charlie
    # prend la parole : la prise de parole est reportée sans réponse, puis
    # refusée — Charlie est absent
    charlie = human("charlie", at(0, 6, act(Action.TAKE_FLOOR)))
    alice = llm("alice", actions=[(0, 6, Action.ASIDE_START, {"participants": ["alice"]})])
    engine, pilot = table([charlie], [alice], latencies={"alice": 1.0})
    pilot.run(until=3.0)
    assert outcomes(charlie) == [(1, REJECTED, RejectReason.FROZEN)]


def test_text_kept_then_given_back_is_answered_once():
    # Zorro coupe Alice à 7, par anticipation ; ce qu'Alice transmet ensuite
    # est gardé ; Benjamin lève la main avant la coupure, qui est jetée : le
    # texte gardé est remis. Chaque requête reçoit une seule réponse de
    # chaque sorte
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
    pilot.run(until=5.0)
    replies = [(request, outcome) for request, outcome, _ in outcomes(alice)]
    assert sorted(replies, key=lambda r: (r[0], r[1].value)) == [
        (1, ACCEPTED),
        (1, COMPLETED),
        (2, ACCEPTED),
        (2, COMPLETED),
        (3, ACCEPTED),
        (3, COMPLETED),
        (4, ACCEPTED),
        (4, COMPLETED),
    ]
    done = completions(alice)
    assert done[3].ticks.diffused == done[3].ticks.total
    assert done[4].result is DONE


def test_a_human_cut_ahead_of_the_present_still_has_the_floor():
    # Zorro coupe Alice à 7, par anticipation ; Alice redemande la parole
    # avant que le présent atteigne la coupure : elle l'a encore
    alice = human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say("Bonjour, comment allez-vous")),
        at(1, 3, act(Action.TAKE_FLOOR)),
    )
    zorro = llm("zorro", segments=[("Pardon.", True)], actions=[(1, 7, Action.TAKE_FLOOR, {})])
    engine, pilot = table([alice], [zorro])
    pilot.run(until=3.0)
    assert (3, REJECTED, RejectReason.ALREADY_SPEAKING) in outcomes(alice)
    assert [e.speaker for e in engine.transcript.events if e.speaker] == ["alice", "zorro"]
