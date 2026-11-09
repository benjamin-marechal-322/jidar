"""`ParticipantActionKind` (I.7, I.8, conception 3) : le catalogue des actions
participant → moteur partagé par les deux voies — la voie LLM le porte
tel quel (alias), la voie humaine y ajoute le canal texte et le porte
dans le message `ACTION` (`ParticipantAction` — espèce + payload)."""

from dataclasses import FrozenInstanceError

import pytest

from jidar.participant import ParticipantAction, ParticipantActionKind
from jidar.participant.reactive import (
    ParticipantMessage,
    ParticipantMessageType,
)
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


def test_human_lane_is_text_channel_plus_action():
    # trois espèces de messages (conception 3) : le canal texte et le message
    # `ACTION` portant le catalogue partagé — miroir du `OPERATION` de la
    # voie moteur
    assert [member.value for member in ParticipantMessageType] == [
        "locution",
        "stop_speaking",
        "action",
    ]


def test_participant_action_carries_the_kind_and_payload():
    # miroir de l'`Interruption` de la voie LLM, sans le tick : l'humain
    # agit immédiatement au présent ; le payload est vide par défaut
    # (I.8)
    action = ParticipantAction(ParticipantActionKind.TAKE_FLOOR)
    assert action.kind is ParticipantActionKind.TAKE_FLOOR
    assert action.payload == {}
    payload = {"participants": ["benjamin"]}
    aside = ParticipantAction(ParticipantActionKind.ASIDE_START, payload)
    assert aside.payload is payload
    with pytest.raises(FrozenInstanceError):
        aside.payload = {}


def test_stop_speaking_message_is_bare():
    """`STOP_SPEAKING` ne porte pas de donnée (conception 3) : `data` est `None`,
    et un `STOP_SPEAKING` portant une donnée est rejeté fail-fast."""
    message = ParticipantMessage(type=ParticipantMessageType.STOP_SPEAKING, data=None)
    assert message.data is None
    with pytest.raises(ValueError, match="STOP_SPEAKING"):
        ParticipantMessage(
            type=ParticipantMessageType.STOP_SPEAKING,
            data=ParticipantAction(ParticipantActionKind.TAKE_FLOOR),
        )


def test_locution_message_carries_the_chunk_text():
    """`LOCUTION` porte le texte du chunk (conception 3, I.4) : le `str` vide est
    permis (la locution vide est un fail-soft moteur, I.4), toute autre
    donnée est rejetée fail-fast."""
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
            data=ParticipantAction(ParticipantActionKind.TAKE_FLOOR),
        )


def test_action_message_carries_a_catalog_action():
    """`ACTION` porte une `ParticipantAction` du catalogue (I.7, I.8) —
    le payload d'aparté voyage avec l'espèce (I.8) ; un `ACTION` sans
    action est rejeté fail-fast."""
    for member in ParticipantActionKind:
        message = ParticipantMessage(
            type=ParticipantMessageType.ACTION,
            data=ParticipantAction(member),
        )
        assert message.data.kind is member
        assert message.data.payload == {}
    payload = {"participants": ["benjamin"]}
    message = ParticipantMessage(
        type=ParticipantMessageType.ACTION,
        data=ParticipantAction(ParticipantActionKind.ASIDE_START, payload),
    )
    assert message.data.payload is payload
    with pytest.raises(ValueError, match="ACTION"):
        ParticipantMessage(type=ParticipantMessageType.ACTION, data=None)
    with pytest.raises(ValueError, match="ACTION"):
        ParticipantMessage(
            type=ParticipantMessageType.ACTION,
            data={"participants": ["benjamin"]},
        )
