from jidar.participant.operation import ReplicaOperation, ReplicaOperationKind
from jidar.participant.speculative import (
    Interruption,
    InterruptionKind,
    LlmResponse,
    LlmSegment,
    ScriptedSpeculativeParticipant,
)
from jidar.transcript import AnnotationType, EventType, Marker
from test_jidar.test_transcript.helpers import (
    extension_content,
    locution_content,
    make_participants,
    make_transcript,
)


def make_llm(participant_id="charlie", segments=(), actions=(), delay_responses=0):
    return ScriptedSpeculativeParticipant(
        participant_id,
        make_participants(),
        segments=list(segments),
        actions=[list(a) for a in actions],
        delay_responses=delay_responses,
    )


def test_apply_locution_reproduces_engine_ticks():
    llm = make_llm()
    reference = make_transcript()
    reference_event = reference.add_locution(
        "charlie", "Je m'appelle Charlie, je suis un LLM et"
    )
    reference.extend_locution(" un personnage de jeu de rôle.")

    base_text, base_cuts = locution_content("Je m'appelle Charlie, je suis un LLM et")
    llm.apply(
        ReplicaOperation(
            kind=ReplicaOperationKind.ADD_LOCUTION,
            data=("charlie", base_text, base_cuts, frozenset()),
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
            data=(Marker(event_index=0, tick=4),),
        )
    )

    replica = llm.replica
    assert len(replica) == 1
    # l'annotation du tick coupé est jetée et son effet d'état est replié
    # (A.22, A.25) : la main redevient levable.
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

    try:
        llm.generate()
        raise AssertionError("le script épuisé doit échouer")
    except ValueError as error:
        assert "épuisé" in str(error)


def test_ask_returns_scripted_actions_of_the_event_in_the_batch():
    llm = make_llm(
        actions=[
            [1, 6, InterruptionKind.TAKE_FLOOR, {}],
            [1, 9, InterruptionKind.RAISE_HAND, {}],
            [0, 2, InterruptionKind.LOWER_HAND, {}],
        ]
    )

    llm.ask(event_index=1, start=0, end=10, version=7)
    responses = llm.poll_responses()
    assert len(responses) == 1
    response = responses[0]
    assert response == LlmResponse(
        version=7,
        event_index=1,
        actions=(
            Interruption(tick=6, kind=InterruptionKind.TAKE_FLOOR),
            Interruption(tick=9, kind=InterruptionKind.RAISE_HAND),
        ),
    )
    assert llm.poll_responses() == []


def test_ask_batch_filters_actions_outside_the_interval():
    llm = make_llm(actions=[[1, 6, InterruptionKind.TAKE_FLOOR, {}]])

    llm.ask(event_index=1, start=7, end=10, version=1)
    (response,) = llm.poll_responses()
    assert response.actions == ()


def test_ask_response_is_tagged_with_the_version_and_delayed():
    llm = make_llm(
        actions=[[1, 6, InterruptionKind.TAKE_FLOOR, {}]], delay_responses=1
    )

    llm.ask(event_index=1, start=0, end=10, version=3)
    assert llm.poll_responses() == []
    (response,) = llm.poll_responses()
    assert response.version == 3
    assert response.event_index == 1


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
        llm.ask(event_index=0, start=0, end=10, version=1)
        response = llm.poll_responses()[0]
        return llm.generate(), response

    assert run() == run()
