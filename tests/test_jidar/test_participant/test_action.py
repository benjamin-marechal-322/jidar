"""`ParticipantActionKind` (I.7, I.8, A.23) : le catalogue des actions
participant → moteur partagé par les deux voies — la voie LLM le porte
tel quel (alias), la voie humaine y ajoute le canal texte (les 9
valeurs partagées réfèrent au catalogue, source unique)."""

from jidar.participant import ParticipantActionKind
from jidar.participant.reactive import ParticipantMessageType
from jidar.participant.speculative import InterruptionKind

SHARED_VALUES = (
    "take_floor",
    "raise_hand",
    "lower_hand",
    "request_aside",
    "cancel_aside_request",
    "aside_start",
    "aside_end",
    "aside_add",
    "aside_remove",
)


def test_shared_catalog_is_the_nine_actions_of_i7_i8():
    assert tuple(member.value for member in ParticipantActionKind) == SHARED_VALUES


def test_llm_lane_is_the_shared_catalog_itself():
    # la voie LLM ne porte pas d'enum séparé : l'alias EST le catalogue
    assert InterruptionKind is ParticipantActionKind
    assert tuple(member.value for member in InterruptionKind) == SHARED_VALUES


def test_human_lane_is_shared_catalog_plus_text_channel():
    shared = {member.name: member.value for member in ParticipantActionKind}
    human = {member.name: member.value for member in ParticipantMessageType}
    assert human == {
        **shared,
        "LOCUTION": "locution",
        "STOP_SPEAKING": "stop_speaking",
    }


def test_human_lane_values_reference_the_catalog():
    # source unique des valeurs partagées : pas de dérive possible
    for member in ParticipantActionKind:
        assert ParticipantMessageType[member.name].value == member.value


def test_values_resolve_on_every_lane():
    assert ParticipantMessageType("take_floor") is ParticipantMessageType.TAKE_FLOOR
    assert InterruptionKind("aside_start") is ParticipantActionKind.ASIDE_START
    assert ParticipantMessageType("locution") is ParticipantMessageType.LOCUTION
    assert ParticipantMessageType("stop_speaking") is ParticipantMessageType.STOP_SPEAKING
