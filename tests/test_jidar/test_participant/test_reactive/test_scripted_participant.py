"""`ScriptedReactiveParticipant` : le script calé sur des marqueurs du
transcript, la pompe du relais (conception 2.1, 3, 2.7).

Le participant réactif ne voit que ce que le moteur diffuse sur son
relais : contenu commité, append-only, jamais de troncature — une étape
du script est due quand la réplique couvre son marqueur (la réplique est
dense, un slot SKIP porte une durée de 0 : un marqueur `t > 0` sur un
SKIP n'est jamais due). Les tests sont unitaires : le relais est alimenté
à la main, le moteur n'est pas impliqué (la voie complète est couverte
par les tests du moteur, `test_engine/`).
"""

import pytest

from jidar.participant import ParticipantAction, ParticipantActionKind
from jidar.participant.operation import ReplicaOperation, ReplicaOperationKind
from jidar.participant.reactive import (
    EngineMessage,
    EngineMessageType,
    HumanScriptStep,
    ParticipantMessage,
    ParticipantMessageType,
    ReactiveParticipantRelay,
    ScriptedReactiveParticipant,
)
from jidar.transcript import EventType, Marker, Participant, ParticipantRole
from test_jidar.test_transcript.helpers import (
    extension_content,
    locution_content,
)

PARTICIPANTS = [
    Participant(id="alice", name="Alice", role=ParticipantRole.GAME_MASTER),
    Participant(id="benjamin", name="Benjamin", role=ParticipantRole.PLAYER),
]

LOCUTION_TEXT, LOCUTION_CUTS = locution_content("Bonjour !")
EXTENSION_PART, EXTENSION_CUTS = extension_content(" Comment allez-vous ?", LOCUTION_TEXT)


def message(type: ParticipantMessageType, text: str | None = None) -> ParticipantMessage:
    return ParticipantMessage(type=type, data=text)


def action_message(kind: ParticipantActionKind) -> ParticipantMessage:
    return ParticipantMessage(
        type=ParticipantMessageType.ACTION, data=ParticipantAction(kind)
    )


def locution_step(at: Marker, text: str) -> HumanScriptStep:
    return HumanScriptStep(at=at, message=message(ParticipantMessageType.LOCUTION, text))


def participant(script=()) -> ScriptedReactiveParticipant:
    return ScriptedReactiveParticipant(
        ReactiveParticipantRelay(), "alice", PARTICIPANTS, list(script)
    )


def push_locution(relay: ReactiveParticipantRelay) -> None:
    relay.put_engine_message(
        EngineMessage(
            type=EngineMessageType.OPERATION,
            data=ReplicaOperation(
                ReplicaOperationKind.ADD_LOCUTION,
                ("alice", LOCUTION_TEXT, LOCUTION_CUTS, None),
            ),
        )
    )


# --------------------------------------------------------------------- #
# La pompe du relais                                                    #
# --------------------------------------------------------------------- #


def test_has_floor_is_counted_and_not_traced():
    part = participant()
    relay = ReactiveParticipantRelay()
    relay.put_engine_message(
        EngineMessage(type=EngineMessageType.HAS_FLOOR, data=None)
    )
    part2 = ScriptedReactiveParticipant(relay, "alice", PARTICIPANTS)
    part2.step()
    assert part2.floors == 1
    assert part2.received == []
    part.step()
    assert part.floors == 0


def test_engine_operations_are_applied_and_traced():
    part = participant()
    relay = part.relay
    push_locution(relay)
    relay.put_engine_message(
        EngineMessage(
            type=EngineMessageType.OPERATION,
            data=ReplicaOperation(
                ReplicaOperationKind.EXTEND_LOCUTION, (EXTENSION_PART, EXTENSION_CUTS)
            ),
        )
    )
    relay.put_engine_message(
        EngineMessage(
            type=EngineMessageType.OPERATION,
            data=ReplicaOperation(ReplicaOperationKind.ADD_SILENCE, (10, None)),
        )
    )
    part.step()

    assert [op.kind for op in part.received] == [
        ReplicaOperationKind.ADD_LOCUTION,
        ReplicaOperationKind.EXTEND_LOCUTION,
        ReplicaOperationKind.ADD_SILENCE,
    ]
    replica = part.replica
    assert replica.event(0).text == LOCUTION_TEXT + EXTENSION_PART
    assert replica.event(0).speaker == "alice"
    assert replica.event(0).duration_ticks == len(LOCUTION_CUTS) + len(EXTENSION_CUTS)
    assert replica.event(1).type is EventType.SILENCE
    assert replica.event(1).duration_ticks == 10


def test_skip_slot_is_dense_and_zero_duration():
    part = participant()
    relay = part.relay
    push_locution(relay)
    relay.put_engine_message(
        EngineMessage(
            type=EngineMessageType.OPERATION,
            data=ReplicaOperation(ReplicaOperationKind.SKIP_EVENT),
        )
    )
    part.step()
    assert len(part.replica) == 2
    assert part.replica.events[1].type is EventType.SKIP
    assert part.replica.events[1].duration_ticks == 0


# --------------------------------------------------------------------- #
# Le script à marqueurs                                                  #
# --------------------------------------------------------------------- #


def test_start_marker_is_always_due():
    # Le départ précède tout : son étape part au premier pas, que la copie
    # ait déjà reçu du contenu ou non — sinon elle bloquerait tout le
    # script derrière elle dès que le moteur a pris un tick d'avance.
    part = participant(
        [
            locution_step(Marker(event_index=-1, boundary=0), "Bonjour !"),
        ]
    )
    relay = part.relay
    push_locution(relay)
    part.step()
    assert relay.get_participant_messages() == [
        message(ParticipantMessageType.LOCUTION, "Bonjour !")
    ]
    assert part.script_exhausted

    fresh = participant([locution_step(Marker(event_index=-1, boundary=0), "Bonjour !")])
    fresh.step()
    assert fresh.relay.get_participant_messages() == [
        message(ParticipantMessageType.LOCUTION, "Bonjour !")
    ]
    assert fresh.script_exhausted


def test_step_is_emitted_once_when_the_marker_is_covered():
    stop = Marker(event_index=0, boundary=LOCUTION_CUTS[-1] // 2)
    part = participant(
        [
            HumanScriptStep(
                at=stop,
                message=action_message(ParticipantActionKind.STOP_SPEAKING),
            ),
        ]
    )
    relay = part.relay
    # La locution n'est pas encore perçue : le marqueur n'est pas couvert.
    part.step()
    assert relay.get_participant_messages() == []
    push_locution(relay)
    part.step()
    assert relay.get_participant_messages() == [
        action_message(ParticipantActionKind.STOP_SPEAKING)
    ]
    assert part.script_exhausted
    # Consommée une seule fois : aucun autre pas ne ré-émet.
    part.step()
    assert relay.get_participant_messages() == []


def test_steps_due_at_the_same_marker_go_out_in_script_order():
    marker = Marker(event_index=0, boundary=1)
    part = participant(
        [
            HumanScriptStep(at=marker, message=action_message(ParticipantActionKind.RAISE_HAND)),
            HumanScriptStep(at=marker, message=action_message(ParticipantActionKind.LOWER_HAND)),
        ]
    )
    push_locution(part.relay)
    part.step()
    assert part.relay.get_participant_messages() == [
        action_message(ParticipantActionKind.RAISE_HAND),
        action_message(ParticipantActionKind.LOWER_HAND),
    ]


def test_a_marker_on_a_skip_slot_with_ticks_is_never_due():
    # La réplique est dense : le slot SKIP porte une durée de 0 — un
    # marqueur calé sur un tick du slot est inatteignable (exactement
    # comme un tick absolu inatteignable) : l'étape n'est jamais émise.
    part = participant(
        [
            HumanScriptStep(
                at=Marker(event_index=1, boundary=1),
                message=action_message(ParticipantActionKind.LOWER_HAND),
            ),
        ]
    )
    relay = part.relay
    push_locution(relay)
    relay.put_engine_message(
        EngineMessage(
            type=EngineMessageType.OPERATION,
            data=ReplicaOperation(ReplicaOperationKind.SKIP_EVENT),
        )
    )
    part.step()
    assert relay.get_participant_messages() == []
    assert not part.script_exhausted
    part.step()
    assert relay.get_participant_messages() == []


def test_a_marker_ahead_of_the_replica_is_never_due():
    part = participant(
        [
            HumanScriptStep(
                at=Marker(event_index=5, boundary=0),
                message=action_message(ParticipantActionKind.LOWER_HAND),
            ),
        ]
    )
    push_locution(part.relay)
    part.step()
    assert part.relay.get_participant_messages() == []
    assert not part.script_exhausted


# --------------------------------------------------------------------- #
# Refus à la construction                                                #
# --------------------------------------------------------------------- #


def test_marker_outside_the_domain_is_rejected():
    for marker in (
        Marker(event_index=-1, boundary=1),
        Marker(event_index=-2, boundary=0),
        Marker(event_index=0, boundary=-1),
    ):
        with pytest.raises(ValueError):
            HumanScriptStep(at=marker, message=action_message(ParticipantActionKind.LOWER_HAND))


def test_a_decreasing_script_is_rejected():
    marker = Marker(event_index=0, boundary=1)
    later = Marker(event_index=0, boundary=2)
    with pytest.raises(ValueError):
        participant(
            [
                HumanScriptStep(
                    at=later,
                    message=action_message(ParticipantActionKind.LOWER_HAND),
                ),
                HumanScriptStep(
                    at=marker,
                    message=action_message(ParticipantActionKind.RAISE_HAND),
                ),
            ]
        )
    # Le repli d'événement (un index postérieur revient en arrière) aussi.
    with pytest.raises(ValueError):
        participant(
            [
                HumanScriptStep(
                    at=Marker(event_index=1, boundary=0),
                    message=action_message(ParticipantActionKind.LOWER_HAND),
                ),
                HumanScriptStep(
                    at=Marker(event_index=0, boundary=9),
                    message=action_message(ParticipantActionKind.RAISE_HAND),
                ),
            ]
        )
