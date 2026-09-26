from jidar.participant.reactive import ReactiveParticipantRelay
from jidar.participant.reactive.engine_message import EngineMessage, EngineMessageType
from jidar.participant.reactive.participant_message import (
    ParticipantMessage,
    ParticipantMessageType,
)


def test_get_engine_messages_reads_engine_queue():
    relay = ReactiveParticipantRelay()
    engine_message = EngineMessage(type=EngineMessageType.VIEW_UPDATE, data="moteur")
    participant_message = ParticipantMessage(type=ParticipantMessageType.SPEECH, data="participant")

    relay.put_engine_message(engine_message)
    relay.put_participant_message(participant_message)

    assert relay.get_engine_messages() == [engine_message]


def test_get_participant_messages_reads_participant_queue():
    relay = ReactiveParticipantRelay()
    engine_message = EngineMessage(type=EngineMessageType.ASK_ACTION, data="moteur")
    participant_message = ParticipantMessage(
        type=ParticipantMessageType.RAISE_HAND, data="participant"
    )

    relay.put_engine_message(engine_message)
    relay.put_participant_message(participant_message)

    assert relay.get_participant_messages() == [participant_message]


def test_queues_are_isolated():
    relay = ReactiveParticipantRelay()
    relay.put_engine_message(EngineMessage(type=EngineMessageType.VIEW_UPDATE, data="a"))
    relay.put_participant_message(ParticipantMessage(type=ParticipantMessageType.SPEECH, data="b"))

    assert relay.get_engine_messages() == [
        EngineMessage(type=EngineMessageType.VIEW_UPDATE, data="a")
    ]
    assert relay.get_participant_messages() == [
        ParticipantMessage(type=ParticipantMessageType.SPEECH, data="b")
    ]
    assert relay.get_participant_messages() == []
