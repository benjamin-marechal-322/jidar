import pytest

from jidar.transcript.model import (
    REVEAL_EVENT_AND_PARTICIPANTS,
    REVEAL_EVENT_ONLY,
    REVEAL_NONE,
    Annotation,
    AnnotationType,
    EventType,
    Marker,
    Participant,
    ParticipantRole,
    Transcript,
)
from jidar.transcript.view import ParticipantView


def make_transcript():
    return Transcript(
        [
            Participant(id="alice", name="Alice", role=ParticipantRole.GAME_MASTER),
            Participant(id="benjamin", name="Benjamin", role=ParticipantRole.PLAYER),
            Participant(id="charlie", name="Charlie", role=ParticipantRole.PLAYER),
            Participant(id="david", name="David", role=ParticipantRole.PLAYER),
        ]
    )


def make_view(transcript, participant_id):
    view = ParticipantView(transcript, participant_id)
    view.apply_event(0)
    return view


def test_visible_event_is_projected():
    transcript = make_transcript()
    transcript.add_locution("charlie", "Bonjour.")
    view = ParticipantView(transcript, "david")
    assert view.apply_event(0) is True
    assert len(view.events) == 1


def test_invisible_event_is_not_projected():
    transcript = make_transcript()
    transcript.add_locution(
        "charlie", "Un secret.", visibility=frozenset({"charlie", "alice"})
    )
    view = ParticipantView(transcript, "david")
    assert view.apply_event(0) is False
    assert view.events == []


def test_annotations_filtered_by_visibility():
    transcript = make_transcript()
    transcript.add_locution("charlie", "Un long discours sur les yeux.")
    transcript.add_annotation(
        0,
        Annotation(
            type=AnnotationType.ASIDE_REQUEST,
            author="benjamin",
            visibility=frozenset({"benjamin", "alice"}),
            position=10,
        ),
    )
    transcript.add_annotation(
        0,
        Annotation(
            type=AnnotationType.HAND_RAISE,
            author="david",
            visibility=transcript.all_participant_ids,
            position=5,
        ),
    )
    assert len(make_view(transcript, "david").events[0].visible_annotations) == 1
    assert len(make_view(transcript, "benjamin").events[0].visible_annotations) == 2
    assert len(make_view(transcript, "charlie").events[0].visible_annotations) == 1


def test_parallel_invisible_annotations_are_isolated_per_author():
    transcript = make_transcript()
    transcript.add_locution("charlie", "Un très long discours aujourd'hui.")
    transcript.add_annotation(
        0,
        Annotation(
            type=AnnotationType.ASIDE_REQUEST,
            author="benjamin",
            visibility=frozenset({"benjamin", "alice"}),
            position=5,
        ),
    )
    transcript.add_annotation(
        0,
        Annotation(
            type=AnnotationType.ASIDE_REQUEST,
            author="david",
            visibility=frozenset({"david", "alice"}),
            position=5,
        ),
    )
    benjamin_view = make_view(transcript, "benjamin")
    david_view = make_view(transcript, "david")
    charlie_view = make_view(transcript, "charlie")
    alice_view = make_view(transcript, "alice")
    assert [a.author for a in benjamin_view.events[0].visible_annotations] == ["benjamin"]
    assert [a.author for a in david_view.events[0].visible_annotations] == ["david"]
    assert charlie_view.events[0].visible_annotations == []
    # le MJ, explicitement inclus dans les deux visibilités, voit les deux, ordonnées
    assert [a.author for a in alice_view.events[0].visible_annotations] == ["benjamin", "david"]


def test_extend_locution_then_read_text():
    transcript = make_transcript()
    transcript.add_locution("charlie", "J'aime les chatons")
    view = make_view(transcript, "david")
    view.extend_locution(3)
    assert view.locution_text_up_to(0) == "J'aime l"
    view.extend_locution(7)
    assert view.locution_text_up_to(0) == "J'aime les chatons"


def test_extend_locution_bounds():
    transcript = make_transcript()
    transcript.add_locution("charlie", "J'aime les chatons")
    view = make_view(transcript, "david")
    with pytest.raises(ValueError):
        view.extend_locution(8)


def test_truncate_to_marker():
    transcript = make_transcript()
    transcript.add_locution("charlie", "J'aime les chatons")
    view = make_view(transcript, "david")
    view.extend_locution(7)
    view.truncate_to(Marker(event_index=0, tick=1))
    assert view.locution_text_up_to(0) == "J"
    assert view.marker() == Marker(event_index=0, tick=1)


def test_truncate_drops_annotations_beyond_cut():
    transcript = make_transcript()
    transcript.add_locution("charlie", "J'aime les chatons")
    transcript.add_annotation(
        0,
        Annotation(
            type=AnnotationType.HAND_RAISE,
            author="david",
            visibility=transcript.all_participant_ids,
            position=13,
        ),
    )
    view = make_view(transcript, "david")
    assert len(view.events[0].visible_annotations) == 1
    view.truncate_to(Marker(event_index=0, tick=4))  # borne 10 < 13
    assert view.events[0].visible_annotations == []


def test_silence_advances_and_extension_reports_duration():
    transcript = make_transcript()
    silence = transcript.add_silence()
    assert silence.duration_ticks == 0
    transcript.extend_silence(0, 3)
    view = make_view(transcript, "david")
    view.advance_silence(3)
    assert view.silence_elapsed_ticks(0) == 3
    assert view.marker() == Marker(event_index=0, tick=3)

    transcript.extend_silence(0, 41)
    extended_view = make_view(transcript, "david")
    assert extended_view.silence_elapsed_ticks(0) == 44  # durée accumulée totale


def test_advance_silence_beyond_accumulated_silence_rejected():
    transcript = make_transcript()
    transcript.add_silence()
    transcript.extend_silence(0, 5)
    view = make_view(transcript, "david")
    with pytest.raises(ValueError):
        view.advance_silence(6)


def test_silence_elapsed_follows_present_not_accumulated():
    # le silence affiche le présent (marqueur), pas la durée accumulée :
    # l'extension du transcript ne déplace pas le présent (A.13).
    transcript = make_transcript()
    transcript.add_silence()
    transcript.extend_silence(0, 41)
    view = make_view(transcript, "david")
    assert view.silence_elapsed_ticks(0) == 41  # présent calé à l'accumulé
    view.advance_silence(3)
    assert view.silence_elapsed_ticks(0) == 3


def test_silence_elapsed_ignores_unprojected_speculation():
    # le silence est le dernier événement projeté de la vue : la spéculation
    # non projetée du transcript ne fait pas basculer la durée en « finale »
    # (A.15) — c'est la dernière projection de la vue qui décide.
    transcript = make_transcript()
    transcript.add_silence()
    transcript.extend_silence(0, 41)
    transcript.add_locution("charlie", "Bonjour.")  # spéculation non projetée
    view = make_view(transcript, "david")
    view.advance_silence(3)
    assert view.silence_elapsed_ticks(0) == 3


def test_frozen_silence_elapsed_is_final_duration():
    transcript = make_transcript()
    transcript.add_silence()
    transcript.extend_silence(0, 41)
    transcript.add_locution("charlie", "Bonjour.")
    view = make_view(transcript, "david")
    view.apply_event(1)
    assert view.silence_elapsed_ticks(0) == 41


def test_absent_participant_sees_only_revelation_marker():
    transcript = make_transcript()
    aside_ids = frozenset({"alice", "benjamin"})
    transcript.add_event(
        EventType.ASIDE_START,
        visibility=aside_ids,
        payload={"participants": ["alice", "benjamin"]},
    )
    transcript.add_event(
        EventType.ASIDE_END,
        visibility=aside_ids,
        payload={"reveal_level": REVEAL_NONE},
    )

    benjamin_view = ParticipantView(transcript, "benjamin")
    benjamin_view.apply_event(0)
    benjamin_view.apply_event(1)
    assert len(benjamin_view.events) == 2

    david_view = ParticipantView(transcript, "david")
    assert david_view.apply_event(0) is False
    assert david_view.apply_event(1) is False
    assert david_view.events == []


def test_revelation_levels_for_absent_participants():
    aside_ids = frozenset({"alice", "benjamin"})

    def with_reveal(level):
        t = make_transcript()
        t.add_event(
            EventType.ASIDE_START,
            visibility=aside_ids,
            payload={"participants": ["alice", "benjamin"]},
        )
        t.add_event(
            EventType.ASIDE_END,
            visibility=aside_ids,
            payload={
                "reveal_level": level,
                "reveal_participants": ["alice", "benjamin", "charlie"],
            },
        )
        return t

    view_none = ParticipantView(with_reveal(REVEAL_NONE), "david")
    assert view_none.apply_event(1) is False
    assert view_none.events == []

    view_event_only = ParticipantView(with_reveal(REVEAL_EVENT_ONLY), "david")
    assert view_event_only.apply_event(1) is True
    assert view_event_only.events[0].reveal_level == REVEAL_EVENT_ONLY

    view_all = ParticipantView(with_reveal(REVEAL_EVENT_AND_PARTICIPANTS), "david")
    assert view_all.apply_event(1) is True
    assert view_all.events[0].reveal_level == REVEAL_EVENT_AND_PARTICIPANTS


def test_view_marker_starts_before_any_event():
    transcript = make_transcript()
    view = ParticipantView(transcript, "david")
    assert view.marker() == Marker(event_index=-1, tick=0)


def test_marker_index_space_is_view_local_with_invisible_event():
    # événement invisible (ev0 du transcript) + événement visible (ev1 du
    # transcript) : le marqueur pointe vers l'index 0 de la vue, pas vers 1.
    transcript = make_transcript()
    aside_ids = frozenset({"alice", "benjamin"})
    transcript.add_event(
        EventType.ASIDE_START,
        visibility=aside_ids,
        payload={"participants": ["alice", "benjamin"]},
    )
    transcript.add_locution("charlie", "Bonjour.")
    view = ParticipantView(transcript, "david")
    assert view.apply_event(0) is False
    assert view.apply_event(1) is True
    assert view.marker() == Marker(event_index=0, tick=0)
    view.extend_locution(1)
    assert view.marker() == Marker(event_index=0, tick=1)
    view.truncate_to(Marker(event_index=0, tick=1))
    assert view.locution_text_up_to(0) == "B"


def test_silence_annotation_projected_by_visibility():
    # la vue projette les annotations par visibilité ; la présentation par
    # défaut ne les affiche qu'à l'atteinte du présent (test_presentation).
    transcript = make_transcript()
    transcript.add_silence()
    transcript.extend_silence(0, 10)
    annotation = Annotation(
        type=AnnotationType.HAND_RAISE,
        author="david",
        visibility=frozenset({"david", "alice"}),
        position=5,
    )
    transcript.add_annotation(0, annotation)
    view = ParticipantView(transcript, "david")
    view.apply_event(0)
    assert view.events[0].visible_annotations == [annotation]
    charlie_view = ParticipantView(transcript, "charlie")
    charlie_view.apply_event(0)
    assert charlie_view.events[0].visible_annotations == []


def test_reveal_marker_index_space_is_view_local():
    transcript = make_transcript()
    aside_ids = frozenset({"alice", "benjamin"})
    transcript.add_event(
        EventType.ASIDE_START,
        visibility=aside_ids,
        payload={"participants": ["alice", "benjamin"]},
    )
    transcript.add_event(
        EventType.ASIDE_END,
        visibility=aside_ids,
        payload={"reveal_level": REVEAL_EVENT_ONLY},
    )
    view = ParticipantView(transcript, "david")
    assert view.apply_event(0) is False
    assert view.apply_event(1) is True
    assert view.marker() == Marker(event_index=0, tick=0)


def test_view_text_grows_with_transcript_extension():
    transcript = make_transcript()
    locution = transcript.add_locution("charlie", "J'aime")
    view = make_view(transcript, "david")
    transcript.extend_locution(0, " les chatons")
    view.extend_locution(len(locution.ticks))
    assert view.locution_text_up_to(0) == "J'aime les chatons"
    assert view.marker() == Marker(event_index=0, tick=len(locution.ticks))


def test_transcript_extension_keeps_the_view_present_stable():
    # l'extension du transcript ne déplace pas le présent de la vue :
    # les coupures du préfixe terminé sont stables (A.12).
    transcript = make_transcript()
    transcript.add_locution("charlie", "J'aime")
    view = make_view(transcript, "david")
    view.extend_locution(2)
    assert view.locution_text_up_to(0) == "J'aime"
    transcript.extend_locution(0, " les chatons")
    assert view.marker() == Marker(event_index=0, tick=2)
    assert view.locution_text_up_to(0) == "J'aime"
