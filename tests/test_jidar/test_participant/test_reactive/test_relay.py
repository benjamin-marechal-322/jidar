import pytest

from jidar.participant import ParticipantAction, ParticipantActionKind
from jidar.participant.operation import ReplicaOperation, ReplicaOperationKind
from jidar.participant.reactive import (
    EngineMessage,
    EngineMessageType,
    ParticipantMessage,
    ParticipantMessageType,
    ReactiveParticipantRelay,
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
    engine_message = EngineMessage(type=EngineMessageType.HAS_FLOOR, data=None)
    participant_message = ParticipantMessage(
        type=ParticipantMessageType.ACTION,
        data=ParticipantAction(ParticipantActionKind.STOP_SPEAKING),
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
            data=ParticipantAction(ParticipantActionKind.TAKE_FLOOR),
        )
    )

    assert relay.get_engine_messages() == [
        EngineMessage(type=EngineMessageType.OPERATION, data=operation)
    ]
    assert relay.get_participant_messages() == [
        ParticipantMessage(
            type=ParticipantMessageType.ACTION,
            data=ParticipantAction(ParticipantActionKind.TAKE_FLOOR),
        )
    ]
    assert relay.get_participant_messages() == []


def test_cancel_aside_request_message_round_trip():
    relay = ReactiveParticipantRelay()
    relay.put_participant_message(
        ParticipantMessage(
            type=ParticipantMessageType.ACTION,
            data=ParticipantAction(ParticipantActionKind.CANCEL_ASIDE_REQUEST),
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
            data=ParticipantAction(ParticipantActionKind.CANCEL_ASIDE_REQUEST),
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
    (conception 3, 2.7) — chaque opération du cœur hormis la troncature est
    constructible, et l'opération est transportée telle quelle (le même
    objet que la voie LLM)."""
    for kind in ReplicaOperationKind:
        if kind is ReplicaOperationKind.TRUNCATE:
            continue
        operation = ReplicaOperation(kind)
        message = EngineMessage(type=EngineMessageType.OPERATION, data=operation)
        assert message.data is operation


def test_truncate_is_rejected_on_the_reactive_lane():
    """Contrat append-only (conception 3) : la voie réactive ne reçoit jamais de
    troncature — le constructeur rejette fail-fast une
    `ReplicaOperation` de kind `TRUNCATE`."""
    with pytest.raises(ValueError, match="append-only"):
        EngineMessage(
            type=EngineMessageType.OPERATION,
            data=ReplicaOperation(ReplicaOperationKind.TRUNCATE),
        )


def test_operation_message_requires_an_operation():
    # Un OPERATION sans opération est rejeté fail-fast (conception 2.7).
    with pytest.raises(ValueError):
        EngineMessage(type=EngineMessageType.OPERATION, data=None)


def test_has_floor_message_is_bare():
    """`HAS_FLOOR` ne porte pas de donnée (conception 3) : `data` est `None`, et
    un `HAS_FLOOR` portant une donnée est rejeté fail-fast."""
    assert EngineMessage(type=EngineMessageType.HAS_FLOOR, data=None).data is None
    with pytest.raises(ValueError):
        EngineMessage(
            type=EngineMessageType.HAS_FLOOR,
            data=ReplicaOperation(ReplicaOperationKind.ADD_SILENCE, (10, None)),
        )
