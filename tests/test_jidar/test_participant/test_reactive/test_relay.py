"""Le relais d'un participant réactif et les messages qu'il porte
(conception 3.4)."""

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
    (conception 3.2, 3.4) — toute opération qui ajoute, donc ni la
    troncature ni le retrait d'une annotation —, transportée telle quelle
    (le même objet que sur la voie spéculative)."""
    for kind in ReplicaOperationKind:
        if kind in (ReplicaOperationKind.TRUNCATE, ReplicaOperationKind.REMOVE_ANNOTATION):
            continue
        operation = ReplicaOperation(kind)
        message = EngineMessage(type=EngineMessageType.OPERATION, data=operation)
        assert message.data is operation


@pytest.mark.parametrize(
    "kind", [ReplicaOperationKind.TRUNCATE, ReplicaOperationKind.REMOVE_ANNOTATION]
)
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


def test_has_floor_message_is_bare():
    """`HAS_FLOOR` ne porte pas de donnée (conception 3) : `data` est `None`, et
    un `HAS_FLOOR` portant une donnée est refusé à la construction."""
    assert EngineMessage(type=EngineMessageType.HAS_FLOOR, data=None).data is None
    with pytest.raises(ValueError):
        EngineMessage(
            type=EngineMessageType.HAS_FLOOR,
            data=ReplicaOperation(ReplicaOperationKind.ADD_SILENCE, (10, None)),
        )
