"""`Action` (spec I.7, I.8, conception 3.3) : le catalogue des actions
participant → moteur, le même sur les deux voies — la voie spéculative le
porte dans l'`Interruption`, la voie réactive dans le message `ACTION`
(`ParticipantAction` — espèce + payload), à côté du canal texte."""

from dataclasses import FrozenInstanceError

import pytest

from jidar.protocol import (
    Action,
    Interruption,
    LlmSegment,
    ParticipantAction,
    ParticipantMessage,
    ParticipantMessageType,
)

SHARED_VALUES = (
    "take_floor",
    "stop_speaking",
    "start_silence",
    "raise_hand",
    "lower_hand",
    "request_aside",
    "cancel_aside_request",
    "aside_start",
    "aside_end",
    "aside_add",
    "aside_remove",
)


def test_shared_catalog_is_the_actions_of_i7_i8():
    assert tuple(member.value for member in Action) == SHARED_VALUES


def test_both_lanes_carry_the_same_catalog():
    # l'action d'un humain et celle qu'un LLM propose à une frontière portent
    # la même espèce
    human = ParticipantAction(Action.TAKE_FLOOR)
    llm = Interruption(boundary=3, kind=Action.TAKE_FLOOR)
    assert human.kind is llm.kind


def test_human_lane_is_text_channel_plus_action():
    # deux espèces de messages (conception 3.4) : le texte et le message
    # `ACTION` portant le catalogue partagé, fin de parole comprise
    assert [member.value for member in ParticipantMessageType] == [
        "locution",
        "action",
    ]


def test_participant_action_carries_the_kind_and_payload():
    # miroir de l'`Interruption` de la voie LLM, sans le tick : l'humain
    # agit immédiatement au présent ; le payload est vide par défaut
    # (I.8)
    action = ParticipantAction(Action.TAKE_FLOOR)
    assert action.kind is Action.TAKE_FLOOR
    assert action.payload == {}
    payload = {"participants": ["benjamin"]}
    aside = ParticipantAction(Action.ASIDE_START, payload)
    assert aside.payload is payload
    with pytest.raises(FrozenInstanceError):
        aside.payload = {}


def test_stop_speaking_is_an_action_of_the_shared_catalog():
    """La fin de parole est une action du catalogue partagé (conception 3.3) :
    sur la voie réactive, un message `ACTION` sans payload."""
    message = ParticipantMessage(
        type=ParticipantMessageType.ACTION,
        data=ParticipantAction(Action.STOP_SPEAKING),
    )
    assert message.data.kind is Action.STOP_SPEAKING
    assert message.data.payload == {}


def test_locution_message_carries_a_piece_of_text():
    """`LOCUTION` porte un morceau de texte (conception 3.4, spec I.4) : la
    chaîne vide est permise (le moteur l'ignore), toute autre donnée est
    refusée à la construction."""
    message = ParticipantMessage(type=ParticipantMessageType.LOCUTION, data="Bonjour !")
    assert message.data == "Bonjour !"
    assert (
        ParticipantMessage(type=ParticipantMessageType.LOCUTION, data="").data == ""
    )
    with pytest.raises(ValueError, match="LOCUTION"):
        ParticipantMessage(type=ParticipantMessageType.LOCUTION, data=None)
    with pytest.raises(ValueError, match="LOCUTION"):
        ParticipantMessage(
            type=ParticipantMessageType.LOCUTION,
            data=ParticipantAction(Action.TAKE_FLOOR),
        )


def test_action_message_carries_a_catalog_action():
    """`ACTION` porte une `ParticipantAction` du catalogue (I.7, I.8) —
    le payload d'aparté voyage avec l'espèce (I.8) ; un `ACTION` sans
    action est refusé à la construction."""
    payloads = {
        Action.ASIDE_START: {"participants": ["benjamin"]},
        Action.ASIDE_ADD: {"participant": "benjamin"},
        Action.ASIDE_REMOVE: {"participant": "benjamin"},
    }
    for member in Action:
        message = ParticipantMessage(
            type=ParticipantMessageType.ACTION,
            data=ParticipantAction(member, payloads.get(member, {})),
        )
        assert message.data.kind is member
        assert message.data.payload == payloads.get(member, {})
    payload = {"participants": ["benjamin"]}
    message = ParticipantMessage(
        type=ParticipantMessageType.ACTION,
        data=ParticipantAction(Action.ASIDE_START, payload),
    )
    assert message.data.payload is payload
    with pytest.raises(ValueError, match="ACTION"):
        ParticipantMessage(type=ParticipantMessageType.ACTION, data=None)
    with pytest.raises(ValueError, match="ACTION"):
        ParticipantMessage(
            type=ParticipantMessageType.ACTION,
            data={"participants": ["benjamin"]},
        )


@pytest.mark.parametrize(
    ("kind", "payload"),
    [
        (Action.ASIDE_START, {}),
        (Action.ASIDE_START, {"participants": "benjamin"}),
        (Action.ASIDE_START, {"participants": [["alice"]]}),
        (Action.ASIDE_ADD, {"participants": ["benjamin"]}),
        (Action.ASIDE_REMOVE, {"participant": 3}),
        (Action.TAKE_FLOOR, {"x": 1}),
        (Action.RAISE_HAND, None),
    ],
)
def test_a_malformed_payload_is_refused(kind, payload):
    """La charge utile se contrôle à la construction, selon l'espèce
    (conception 3.3) : ni le moteur ni le transcript ne la reçoivent mal
    formée."""
    with pytest.raises(ValueError):
        ParticipantAction(kind, payload)
    with pytest.raises(ValueError):
        Interruption(boundary=1, kind=kind, payload=payload)


def test_an_interruption_is_at_a_frontier_after_the_opening():
    Interruption(boundary=1, kind=Action.TAKE_FLOOR)
    for boundary in (0, -3):
        with pytest.raises(ValueError):
            Interruption(boundary=boundary, kind=Action.TAKE_FLOOR)


def test_an_empty_segment_is_final():
    assert LlmSegment("", final=True).text == ""
    with pytest.raises(ValueError):
        LlmSegment("  ", final=False)
