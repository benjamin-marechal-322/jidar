"""`ScriptedSpeculativeParticipant` : la copie mise à jour par les opérations
du moteur, les segments et les actions scriptés (conception 3.5, 3.6)."""

import pytest

from jidar.participant.operation import ReplicaOperation, ReplicaOperationKind
from jidar.participant.speculative import (
    Interruption,
    InterruptionKind,
    LlmSegment,
    ScriptedSpeculativeParticipant,
)
from jidar.transcript import (
    AnnotationType,
    EventType,
    Marker,
    Participant,
    ParticipantRole,
    Transcript,
)
from test_jidar.test_transcript.helpers import extension_content, locution_content

PARTICIPANTS = [
    Participant(id="alice", name="Alice", role=ParticipantRole.GAME_MASTER),
    Participant(id="benjamin", name="Benjamin", role=ParticipantRole.PLAYER),
    Participant(id="zorro", name="Zorro", role=ParticipantRole.PLAYER),
    Participant(id="yoko", name="Yoko", role=ParticipantRole.PLAYER),
]


def make_llm(participant_id="zorro", segments=(), actions=()):
    return ScriptedSpeculativeParticipant(
        participant_id,
        PARTICIPANTS,
        segments=list(segments),
        actions=[list(a) for a in actions],
    )


def test_apply_locution_reproduces_engine_ticks():
    llm = make_llm()
    reference = Transcript(PARTICIPANTS)
    reference_event = reference.add_locution("zorro", "Je m'appelle Zorro, je suis un LLM et")
    reference.extend_locution(" un personnage de jeu de rôle.")

    base_text, base_cuts = locution_content("Je m'appelle Zorro, je suis un LLM et")
    llm.apply(
        ReplicaOperation(
            kind=ReplicaOperationKind.ADD_LOCUTION,
            data=("zorro", base_text, base_cuts, frozenset()),
        )
    )
    llm.apply(
        ReplicaOperation(
            kind=ReplicaOperationKind.EXTEND_LOCUTION,
            data=extension_content(
                " un personnage de jeu de rôle.", base_text
            ),
        )
    )

    replica_event = llm.replica.event(0)
    assert replica_event.text == reference_event.text
    assert replica_event.cuts == reference_event.cuts
    assert replica_event.ticks == reference_event.ticks


def test_apply_truncate_rolls_back_the_speculative_state():
    llm = make_llm()
    llm.apply(
        ReplicaOperation(
            kind=ReplicaOperationKind.ADD_LOCUTION,
            data=("zorro", *locution_content("Bonjour ! Comment allez-vous ?"), frozenset()),
        )
    )
    llm.apply(
        ReplicaOperation(
            kind=ReplicaOperationKind.ADD_ANNOTATION,
            data=(
                AnnotationType.HAND_RAISE,
                "zorro",
                frozenset({"alice", "benjamin", "zorro", "yoko"}),
                None,
                {},
            ),
        )
    )
    llm.apply(
        ReplicaOperation(
            kind=ReplicaOperationKind.ADD_SILENCE,
            data=(10, frozenset()),
        )
    )
    llm.apply(
        ReplicaOperation(
            kind=ReplicaOperationKind.TRUNCATE,
            data=(Marker(event_index=0, boundary=4),),
        )
    )

    replica = llm.replica
    assert len(replica) == 1
    # l'annotation du tick coupé est jetée et son effet d'état est replié
    # (conception 2.6) : la main redevient levable.
    assert replica.event(0).duration_ticks == 4
    assert replica.event(0).annotations == {}
    assert replica.state.hands_raised == frozenset()


def test_skip_event_reserves_a_dense_slot():
    llm = make_llm()
    llm.apply(
        ReplicaOperation(
            kind=ReplicaOperationKind.ADD_LOCUTION,
            data=("yoko", *locution_content("Bonjour !"), frozenset()),
        )
    )
    llm.apply(ReplicaOperation(kind=ReplicaOperationKind.SKIP_EVENT))
    llm.apply(
        ReplicaOperation(kind=ReplicaOperationKind.ADD_SILENCE, data=(10, frozenset()))
    )

    assert llm.replica.events[1].type is EventType.SKIP
    assert len(llm.replica) == 3


def test_generate_returns_segments_in_order_and_fails_when_exhausted():
    llm = make_llm(segments=[(" Je m'appelle Zorro,", False), (" je suis un LLM et ", True)])

    first = llm.generate()
    second = llm.generate()
    assert first == LlmSegment(text=" Je m'appelle Zorro,", final=False)
    assert second == LlmSegment(text=" je suis un LLM et ", final=True)
    assert llm.generates == 2

    with pytest.raises(ValueError, match="épuisé"):
        llm.generate()


def test_ask_returns_scripted_actions_of_the_event_in_the_batch():
    llm = make_llm(
        actions=[
            [1, 6, InterruptionKind.TAKE_FLOOR, {}],
            [1, 9, InterruptionKind.RAISE_HAND, {}],
            [0, 2, InterruptionKind.LOWER_HAND, {}],
        ]
    )

    actions = llm.ask(event_index=1, start=0, end=10)
    assert actions == [
        Interruption(boundary=6, kind=InterruptionKind.TAKE_FLOOR),
        Interruption(boundary=9, kind=InterruptionKind.RAISE_HAND),
    ]
    # une action est proposée une seule fois : la seconde ask du même
    # intervalle est vide
    assert llm.ask(event_index=1, start=0, end=10) == []


def test_ask_batch_filters_actions_outside_the_interval():
    llm = make_llm(actions=[[1, 6, InterruptionKind.TAKE_FLOOR, {}]])

    assert llm.ask(event_index=1, start=7, end=10) == []


def test_ask_batch_covers_the_boundaries_after_its_ticks():
    # Le lot des ticks [start, end[ couvre les frontières ]start, end] :
    # la frontière start (avant le premier tick du lot) appartient au lot
    # précédent, la frontière end (après le dernier tick) à ce lot.
    llm = make_llm(
        actions=[
            [1, 3, InterruptionKind.RAISE_HAND, {}],
            [1, 6, InterruptionKind.TAKE_FLOOR, {}],
        ]
    )

    assert llm.ask(event_index=1, start=3, end=6) == [
        Interruption(boundary=6, kind=InterruptionKind.TAKE_FLOOR)
    ]
    assert llm.ask(event_index=1, start=0, end=3) == [
        Interruption(boundary=3, kind=InterruptionKind.RAISE_HAND)
    ]


def test_two_scripted_participants_are_deterministic():
    def run():
        llm = make_llm(
            segments=[(" Je m'appelle Zorro,", False)],
            actions=[[1, 6, InterruptionKind.TAKE_FLOOR, {}]],
        )
        llm.apply(
            ReplicaOperation(
                kind=ReplicaOperationKind.ADD_SILENCE, data=(10, frozenset())
            )
        )
        actions = llm.ask(event_index=0, start=0, end=10)
        return llm.generate(), actions

    assert run() == run()
