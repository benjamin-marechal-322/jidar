"""Le relais d'un participant réactif et les messages qu'il porte
(conception 3.4)."""

import pytest

from jidar.protocol import (
    Action,
    Completion,
    CompletionResult,
    EngineMessage,
    EngineMessageType,
    InOrder,
    Outcome,
    ParticipantAction,
    ParticipantMessage,
    ParticipantMessageType,
    ProtocolError,
    ReactiveParticipantRelay,
    RejectReason,
    ReplicaOperation,
    ReplicaOperationKind,
    Reply,
    TextTicks,
    is_valid_seq,
)


def test_get_engine_messages_reads_engine_queue():
    relay = ReactiveParticipantRelay()
    engine_message = EngineMessage(
        type=EngineMessageType.OPERATION,
        data=ReplicaOperation(
            ReplicaOperationKind.ADD_LOCUTION,
            ("alice", "Bonjour", (1, 4, 7), frozenset()),
        ),
    )
    participant_message = ParticipantMessage(
        type=ParticipantMessageType.LOCUTION, data="participant"
    )

    relay.put_engine_message(engine_message)
    relay.put_participant_message(participant_message)

    assert relay.get_engine_messages() == [engine_message]


def test_get_participant_messages_reads_participant_queue():
    relay = ReactiveParticipantRelay()
    engine_message = EngineMessage(
        type=EngineMessageType.REPLY, data=Reply(1, Outcome.ACCEPTED), seq=1
    )
    participant_message = ParticipantMessage(
        type=ParticipantMessageType.ACTION,
        data=ParticipantAction(Action.STOP_SPEAKING),
    )

    relay.put_engine_message(engine_message)
    relay.put_participant_message(participant_message)

    assert relay.get_participant_messages() == [participant_message]


def test_queues_are_isolated():
    relay = ReactiveParticipantRelay()
    operation = ReplicaOperation(
        ReplicaOperationKind.ADD_LOCUTION,
        ("alice", "Bonjour", (1, 4, 7), frozenset()),
    )
    relay.put_engine_message(
        EngineMessage(type=EngineMessageType.OPERATION, data=operation)
    )
    relay.put_participant_message(
        ParticipantMessage(
            type=ParticipantMessageType.ACTION,
            data=ParticipantAction(Action.TAKE_FLOOR),
        )
    )

    assert relay.get_engine_messages() == [
        EngineMessage(type=EngineMessageType.OPERATION, data=operation)
    ]
    assert relay.get_participant_messages() == [
        ParticipantMessage(
            type=ParticipantMessageType.ACTION,
            data=ParticipantAction(Action.TAKE_FLOOR),
        )
    ]
    assert relay.get_participant_messages() == []


def test_cancel_aside_request_message_round_trip():
    relay = ReactiveParticipantRelay()
    relay.put_participant_message(
        ParticipantMessage(
            type=ParticipantMessageType.ACTION,
            data=ParticipantAction(Action.CANCEL_ASIDE_REQUEST),
        )
    )
    relay.put_engine_message(
        EngineMessage(
            type=EngineMessageType.OPERATION,
            data=ReplicaOperation(
                ReplicaOperationKind.EXTEND_LOCUTION, (" suite", (2,))
            ),
        )
    )

    assert relay.get_participant_messages() == [
        ParticipantMessage(
            type=ParticipantMessageType.ACTION,
            data=ParticipantAction(Action.CANCEL_ASIDE_REQUEST),
        )
    ]
    assert relay.get_engine_messages() == [
        EngineMessage(
            type=EngineMessageType.OPERATION,
            data=ReplicaOperation(
                ReplicaOperationKind.EXTEND_LOCUTION, (" suite", (2,))
            ),
        )
    ]


def test_operation_message_carries_the_replica_operation():
    """Le message OPERATION porte la `ReplicaOperation` du cœur elle-même
    (conception 3.2, 3.4) — toute opération qui ajoute, donc ni la
    troncature ni le retrait d'une annotation ou d'une fin —, transportée
    telle quelle (le même objet que sur la voie spéculative)."""
    for kind in ReplicaOperationKind:
        if kind in UNDOING:
            continue
        operation = ReplicaOperation(kind)
        message = EngineMessage(type=EngineMessageType.OPERATION, data=operation)
        assert message.data is operation


UNDOING = (
    ReplicaOperationKind.TRUNCATE,
    ReplicaOperationKind.REMOVE_ANNOTATION,
    ReplicaOperationKind.REMOVE_END,
)


@pytest.mark.parametrize("kind", UNDOING)
def test_nothing_is_undone_on_the_reactive_lane(kind):
    """La voie réactive ne reçoit que du contenu entendu, qui ne se défait
    pas (conception 3.1, 3.2) : ni troncature, ni retrait d'une annotation —
    le constructeur les refuse."""
    with pytest.raises(ValueError, match="append-only"):
        EngineMessage(type=EngineMessageType.OPERATION, data=ReplicaOperation(kind))


def test_operation_message_requires_an_operation():
    # Un OPERATION sans opération est refusé à la construction (conception 3.4).
    with pytest.raises(ValueError):
        EngineMessage(type=EngineMessageType.OPERATION, data=None)


def test_reply_and_error_messages_carry_their_data():
    """`REPLY` porte une `Reply`, `ERROR` une `ProtocolError` (conception 3.4) ;
    toute autre donnée est refusée à la construction."""
    reply = Reply(3, Outcome.REJECTED, RejectReason.NOT_SPEAKING, "il n'a pas la parole")
    assert EngineMessage(EngineMessageType.REPLY, reply, seq=7).data is reply
    assert EngineMessage(EngineMessageType.ERROR, ProtocolError("illisible")).seq is None
    with pytest.raises(ValueError):
        EngineMessage(EngineMessageType.REPLY, ProtocolError("illisible"))
    with pytest.raises(ValueError):
        EngineMessage(
            EngineMessageType.ERROR,
            ReplicaOperation(ReplicaOperationKind.ADD_SILENCE, (10, None)),
        )


def test_a_reply_carries_what_its_outcome_needs():
    """Un refus porte sa raison, un achèvement ce qu'est devenue la requête,
    et rien d'autre (spec II.5)."""
    with pytest.raises(ValueError):
        Reply(1, Outcome.REJECTED)
    with pytest.raises(ValueError):
        Reply(1, Outcome.ACCEPTED, RejectReason.FROZEN)
    with pytest.raises(ValueError):
        Reply(1, Outcome.COMPLETED)
    with pytest.raises(ValueError):
        Completion(CompletionResult.CANCELLED)
    with pytest.raises(ValueError):
        TextTicks(2, 2, 3)
    done = Completion(CompletionResult.DONE, TextTicks(2, 1, 3))
    assert Reply(1, Outcome.COMPLETED, completion=done).completion.ticks.total == 3


def test_messages_are_put_back_in_order():
    """Chaque côté traite les messages dans l'ordre de leurs numéros, met de
    côté ceux qui arrivent en avance, et reconnaît un numéro déjà traité
    (conception 3.4)."""
    order = InOrder()
    assert order.push(2, "b") == []
    assert order.push(1, "a") == ["a", "b"]
    assert order.push(2, "b") is None
    assert order.push(4, "d") == []
    assert order.push(4, "d") == []
    assert order.push(3, "c") == ["c", "d"]
    with pytest.raises(ValueError):
        order.push(0, "x")
    assert not is_valid_seq(True) and not is_valid_seq("1") and is_valid_seq(1)
