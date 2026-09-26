import pytest

from jidar.transcript.model import (
    Annotation,
    AnnotationType,
    Document,
    EventType,
    Participant,
    ParticipantRole,
    Transcript,
)


def make_participants():
    return [
        Participant(id="alice", name="Alice", role=ParticipantRole.GAME_MASTER),
        Participant(id="benjamin", name="Benjamin", role=ParticipantRole.PLAYER),
        Participant(id="charlie", name="Charlie", role=ParticipantRole.PLAYER),
        Participant(id="david", name="David", role=ParticipantRole.PLAYER),
    ]


def make_transcript():
    return Transcript(make_participants())


def test_requires_exactly_one_game_master():
    with pytest.raises(ValueError):
        Transcript(
            [
                Participant(id="a", name="A", role=ParticipantRole.PLAYER),
                Participant(id="b", name="B", role=ParticipantRole.PLAYER),
            ]
        )
    with pytest.raises(ValueError):
        Transcript(
            [
                Participant(id="a", name="A", role=ParticipantRole.GAME_MASTER),
                Participant(id="b", name="B", role=ParticipantRole.GAME_MASTER),
            ]
        )


def test_participant_ids_are_unique():
    with pytest.raises(ValueError):
        Transcript(
            [
                Participant(id="a", name="A", role=ParticipantRole.GAME_MASTER),
                Participant(id="a", name="B", role=ParticipantRole.PLAYER),
            ]
        )


def test_game_master_lookup():
    transcript = make_transcript()
    assert transcript.game_master().id == "alice"


def test_locution_is_normalized_and_cut():
    transcript = make_transcript()
    event = transcript.add_locution("charlie", "  J'aime les chatons  ")
    assert event.type is EventType.LOCUTION
    assert event.text == "J'aime les chatons"
    assert event.speaker == "charlie"
    assert event.ticks == ["J", "'aime", " l", "es", " ch", "at", "ons"]
    assert event.duration_ticks is None


def test_events_are_ordered_and_indexed():
    transcript = make_transcript()
    first = transcript.add_locution("charlie", "Bonsoir.")
    second = transcript.add_silence()
    assert len(transcript) == 2
    assert transcript.events[0] is first
    assert transcript.events[1] is second
    assert transcript.event(1) is second


def test_visibility_defaults_to_everyone():
    transcript = make_transcript()
    event = transcript.add_silence()
    assert event.visibility == transcript.all_participant_ids


def test_visibility_can_be_restricted():
    transcript = make_transcript()
    event = transcript.add_event(
        EventType.ASIDE_START, visibility=frozenset({"alice", "benjamin"})
    )
    assert event.visibility == frozenset({"alice", "benjamin"})


def test_silence_open_then_closed():
    transcript = make_transcript()
    silence = transcript.add_silence()
    assert silence.duration_ticks is None
    transcript.close_silence(0, 41)
    assert silence.duration_ticks == 41


def test_silence_close_validation():
    transcript = make_transcript()
    transcript.add_silence()
    with pytest.raises(ValueError):
        transcript.close_silence(0, 0)  # durée nulle
    transcript.close_silence(0, 20)
    with pytest.raises(ValueError):
        transcript.close_silence(0, 30)  # déjà fermé


def test_close_silence_rejects_non_silence():
    transcript = make_transcript()
    transcript.add_locution("charlie", "Hello.")
    with pytest.raises(ValueError):
        transcript.close_silence(0, 5)


def test_annotation_on_locution():
    transcript = make_transcript()
    transcript.add_locution("charlie", "J'accepte qu'on me bande les yeux.")
    annotation = Annotation(
        type=AnnotationType.ASIDE_REQUEST,
        author="benjamin",
        visibility=frozenset({"benjamin", "alice"}),
        position=4,
    )
    transcript.add_annotation(0, annotation)
    assert transcript.event(0).annotations == [annotation]


def test_annotation_on_instantaneous_event_is_rejected():
    transcript = make_transcript()
    transcript.add_event(EventType.ASIDE_START, payload={"participants": ["alice"]})
    with pytest.raises(ValueError):
        transcript.add_annotation(
            0,
            Annotation(
                type=AnnotationType.HAND_RAISE,
                author="charlie",
                visibility=frozenset({"charlie", "alice"}),
                position=0,
            ),
        )


def test_annotation_on_silence_with_tick_offset():
    transcript = make_transcript()
    transcript.add_silence()
    transcript.close_silence(0, 10)
    annotation = Annotation(
        type=AnnotationType.HAND_RAISE,
        author="david",
        visibility=frozenset({"david", "alice"}),
        position=4,
    )
    transcript.add_annotation(0, annotation)
    assert transcript.event(0).annotations == [annotation]


def test_annotation_on_open_silence_has_no_upper_bound():
    transcript = make_transcript()
    transcript.add_silence()
    transcript.add_annotation(
        0,
        Annotation(
            type=AnnotationType.HAND_RAISE,
            author="david",
            visibility=frozenset({"david", "alice"}),
            position=99,
        ),
    )
    assert len(transcript.event(0).annotations) == 1


def test_annotation_on_silence_position_bounds():
    transcript = make_transcript()
    transcript.add_silence()
    transcript.close_silence(0, 10)
    for position in (-1, 10):
        with pytest.raises(ValueError):
            transcript.add_annotation(
                0,
                Annotation(
                    type=AnnotationType.HAND_RAISE,
                    author="david",
                    visibility=frozenset({"david"}),
                    position=position,
                ),
            )


def test_annotation_visibility_must_fit_host_event():
    transcript = make_transcript()
    transcript.add_locution(
        "charlie", "Un aparté secret.", visibility=frozenset({"alice", "benjamin"})
    )
    with pytest.raises(ValueError):
        transcript.add_annotation(
            0,
            Annotation(
                type=AnnotationType.HAND_RAISE,
                author="david",
                visibility=frozenset({"david"}),
                position=1,
            ),
        )


def test_annotation_author_must_perceive_it():
    transcript = make_transcript()
    transcript.add_locution("charlie", "Un aparté secret.")
    with pytest.raises(ValueError):
        transcript.add_annotation(
            0,
            Annotation(
                type=AnnotationType.ASIDE_REQUEST,
                author="benjamin",
                visibility=frozenset({"alice"}),
                position=1,
            ),
        )


def test_annotation_position_bounds():
    transcript = make_transcript()
    transcript.add_locution("charlie", "Bonjour.")
    with pytest.raises(ValueError):
        transcript.add_annotation(
            0,
            Annotation(
                type=AnnotationType.HAND_RAISE,
                author="charlie",
                visibility=frozenset({"charlie", "alice", "benjamin", "david"}),
                position=8,
            ),
        )
    with pytest.raises(ValueError):
        transcript.add_annotation(
            0,
            Annotation(
                type=AnnotationType.HAND_RAISE,
                author="charlie",
                visibility=frozenset({"charlie", "alice", "benjamin", "david"}),
                position=-1,
            ),
        )


def test_documents_are_stored_separately_and_referenced():
    # l'octroi d'un document est une annotation (I.2) portant document_id et
    # destinataires dans son payload ; le document lui-même reste stocké à part.
    transcript = make_transcript()
    document = Document(id="lettre", content="Cher ami...", metadata={"title": "Lettre du port"})
    transcript.add_document(document)
    locution = transcript.add_locution("alice", "Voici la lettre.")
    annotation = Annotation(
        type=AnnotationType.DOCUMENT_GRANT,
        author="alice",
        visibility=transcript.all_participant_ids,
        position=1,
        payload={"document_id": "lettre", "participants": ["charlie", "david"]},
    )
    transcript.add_annotation(transcript.events.index(locution), annotation)
    assert transcript.documents == {"lettre": document}
    assert transcript.document("lettre").content == "Cher ami..."
    assert locution.annotations == [annotation]
    assert annotation.payload["document_id"] == "lettre"


def test_annotations_never_carry_annotations():
    # structurelle : une Annotation ne possède pas de champ d'annotations.
    assert not hasattr(Annotation, "annotations") or (
        "annotations" not in Annotation.__dataclass_fields__
    )


def test_absolute_tick_is_derived_prefix_sum():
    # aucun horodatage absolu stocké : la position dérive de l'ordre + durées.
    transcript = make_transcript()
    first = transcript.add_locution("charlie", "J'aime les chatons")  # 7 ticks
    transcript.add_silence()
    transcript.close_silence(1, 10)
    transcript.add_locution("david", "Ok.")
    assert transcript.absolute_tick(0) == 0
    assert transcript.absolute_tick(1) == len(first.ticks)
    assert transcript.absolute_tick(2) == len(first.ticks) + 10
    assert transcript.absolute_tick(3) == len(first.ticks) + 10 + 1


def test_event_tick_count_by_type():
    transcript = make_transcript()
    locution = transcript.add_locution("charlie", "J'aime les chatons")
    silence = transcript.add_silence()
    aside = transcript.add_event(EventType.ASIDE_START, payload={"participants": ["alice"]})
    assert transcript.event_tick_count(locution) == len(locution.ticks)
    with pytest.raises(ValueError):
        transcript.event_tick_count(silence)  # ouvert : pas de durée
    transcript.close_silence(1, 5)
    assert transcript.event_tick_count(silence) == 5
    assert transcript.event_tick_count(aside) == 1
