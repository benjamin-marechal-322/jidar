from jidar.participant.operation import ReplicaOperationKind
from jidar.participant.reactive import ReactiveParticipantRelay
from jidar.participant.reactive.engine_message import EngineMessage, EngineMessageType
from jidar.participant.reactive.participant_message import (
    ParticipantMessage,
    ParticipantMessageType,
)


def test_get_engine_messages_reads_engine_queue():
    relay = ReactiveParticipantRelay()
    engine_message = EngineMessage(
        type=EngineMessageType.ADD_LOCUTION,
        data=("alice", "Bonjour", (1, 4, 7), frozenset()),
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
        type=ParticipantMessageType.STOP_SPEAKING, data=None
    )

    relay.put_engine_message(engine_message)
    relay.put_participant_message(participant_message)

    assert relay.get_participant_messages() == [participant_message]


def test_queues_are_isolated():
    relay = ReactiveParticipantRelay()
    relay.put_engine_message(
        EngineMessage(type=EngineMessageType.ADD_LOCUTION, data="a")
    )
    relay.put_participant_message(
        ParticipantMessage(type=ParticipantMessageType.TAKE_FLOOR, data=None)
    )

    assert relay.get_engine_messages() == [
        EngineMessage(type=EngineMessageType.ADD_LOCUTION, data="a")
    ]
    assert relay.get_participant_messages() == [
        ParticipantMessage(type=ParticipantMessageType.TAKE_FLOOR, data=None)
    ]
    assert relay.get_participant_messages() == []


def test_cancel_aside_request_message_round_trip():
    relay = ReactiveParticipantRelay()
    relay.put_participant_message(
        ParticipantMessage(type=ParticipantMessageType.CANCEL_ASIDE_REQUEST, data=None)
    )
    relay.put_engine_message(
        EngineMessage(
            type=EngineMessageType.EXTEND_LOCUTION, data=(" suite", (2,))
        )
    )

    assert relay.get_participant_messages() == [
        ParticipantMessage(type=ParticipantMessageType.CANCEL_ASIDE_REQUEST, data=None)
    ]
    assert relay.get_engine_messages() == [
        EngineMessage(type=EngineMessageType.EXTEND_LOCUTION, data=(" suite", (2,)))
    ]


def test_engine_message_values_mirror_the_replica_operations():
    """Le miroir moteur → réplique repose sur la correspondance des
    valeurs (A.23, A.24) : chaque opération du cœur diffusée par le
    moteur porte un nom et une valeur existants dans
    `ReplicaOperationKind` — `HAS_FLOOR` est propre au moteur."""
    for engine_type in EngineMessageType:
        if engine_type is EngineMessageType.HAS_FLOOR:
            continue
        assert ReplicaOperationKind(engine_type.value).value == engine_type.value
