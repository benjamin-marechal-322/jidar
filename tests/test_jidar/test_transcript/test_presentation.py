from jidar.transcript.model import (
    REVEAL_EVENT_AND_PARTICIPANTS,
    REVEAL_EVENT_ONLY,
    Annotation,
    AnnotationType,
    Document,
    EventType,
    Participant,
    ParticipantRole,
    Transcript,
)
from jidar.transcript.presentation import TextFormat, render_view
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


def scenario_i2():
    """Scénario I.2 de la spec : Charlie parle, Benjamin demande un aparté au MJ."""
    transcript = make_transcript()
    transcript.add_locution(
        "charlie",
        "J'accepte qu'on me bande les yeux mais pas qu'on me lie les mains.",
    )
    position = len("J'accepte qu'on me bande les yeux")
    transcript.add_annotation(
        0,
        Annotation(
            type=AnnotationType.ASIDE_REQUEST,
            author="benjamin",
            visibility=frozenset({"benjamin", "alice"}),
            position=position,
        ),
    )
    return transcript


def view_of(transcript, participant_id):
    view = ParticipantView(transcript, participant_id)
    view.apply_event(0)
    return view


def test_spec_scenario_i2_requester_view():
    transcript = scenario_i2()
    expected = (
        "[Charlie parle] J'accepte qu'on me bande les yeux "
        "[Benjamin demande un aparté] "
        "mais pas qu'on me lie les mains."
    )
    assert render_view(view_of(transcript, "benjamin")) == expected


def test_spec_scenario_i2_game_master_view():
    transcript = scenario_i2()
    expected = (
        "[Charlie parle] J'accepte qu'on me bande les yeux "
        "[Benjamin demande un aparté] "
        "mais pas qu'on me lie les mains."
    )
    assert render_view(view_of(transcript, "alice")) == expected


def test_spec_scenario_i2_other_participants_view():
    transcript = scenario_i2()
    expected = "[Charlie parle] J'accepte qu'on me bande les yeux mais pas qu'on me lie les mains."
    assert render_view(view_of(transcript, "charlie")) == expected
    assert render_view(view_of(transcript, "david")) == expected


def test_game_master_locution_head():
    transcript = make_transcript()
    transcript.add_locution("alice", "Tu arrives enfin.")
    view = view_of(transcript, "charlie")
    assert render_view(view) == "[MJ Alice parle] Tu arrives enfin."


def test_player_locution_head():
    transcript = make_transcript()
    transcript.add_locution("benjamin", "Je reste.")
    view = view_of(transcript, "charlie")
    assert render_view(view) == "[Benjamin parle] Je reste."


def test_silence_marker():
    transcript = make_transcript()
    transcript.add_silence()
    transcript.extend_silence(0, 41)
    view = view_of(transcript, "charlie")
    assert render_view(view) == "[Silence 4.1 s]"


def test_silence_marker_grows_with_present():
    # flux synchrone (A.13) : le moteur pilote extend_silence et
    # advance_silence en même temps.
    transcript = make_transcript()
    transcript.add_silence()
    view = view_of(transcript, "charlie")
    transcript.extend_silence(0, 3)
    view.advance_silence(1)
    assert render_view(view) == "[Silence 0.1 s]"
    view.advance_silence(3)
    assert render_view(view) == "[Silence 0.3 s]"


def test_silence_annotation_marker():
    # la vue capture les annotations à la projection (III.6) : le segment est
    # généré (durée + annotations) puis projeté ; la position de l'annotation
    # est bornée par la durée accumulée (A.15).
    transcript = make_transcript()
    transcript.add_silence()
    transcript.extend_silence(0, 3)
    transcript.add_annotation(
        0,
        Annotation(
            type=AnnotationType.HAND_RAISE,
            author="david",
            visibility=transcript.all_participant_ids,
            position=2,
        ),
    )
    view = view_of(transcript, "david")
    assert render_view(view) == "[Silence 0.3 s] [David lève la main]"


def test_hand_raise_annotation():
    transcript = make_transcript()
    transcript.add_locution("charlie", "Un long discours.")
    transcript.add_annotation(
        0,
        Annotation(
            type=AnnotationType.HAND_RAISE,
            author="david",
            visibility=transcript.all_participant_ids,
            position=3,
        ),
    )
    view = view_of(transcript, "david")
    assert render_view(view) == "[Charlie parle] Un [David lève la main] long discours."


def test_hand_lower_annotation():
    transcript = make_transcript()
    transcript.add_locution("charlie", "Un long discours.")
    transcript.add_annotation(
        0,
        Annotation(
            type=AnnotationType.HAND_LOWER,
            author="david",
            visibility=transcript.all_participant_ids,
            position=3,
        ),
    )
    view = view_of(transcript, "david")
    assert render_view(view) == "[Charlie parle] Un [David baisse la main] long discours."


def test_aside_events_rendering():
    transcript = make_transcript()
    aside_ids = frozenset({"alice", "benjamin"})
    transcript.add_event(
        EventType.ASIDE_START,
        visibility=aside_ids,
        payload={"participants": ["alice", "benjamin"]},
    )
    transcript.add_event(
        EventType.ASIDE_REMOVE_PARTICIPANT,
        visibility=aside_ids,
        payload={"participant": "benjamin"},
    )
    transcript.add_event(
        EventType.ASIDE_END,
        visibility=aside_ids,
        payload={
            "reveal_level": REVEAL_EVENT_ONLY,
            "reveal_participants": ["alice", "benjamin"],
        },
    )

    alice_view = ParticipantView(transcript, "alice")
    for index in range(3):
        alice_view.apply_event(index)
    assert (
        render_view(alice_view)
        == "[Aparté : MJ Alice, Benjamin] [Benjamin quitte l'aparté] [Fin d'aparté]"
    )

    charlie_view = ParticipantView(transcript, "charlie")
    for index in range(3):
        charlie_view.apply_event(index)
    assert render_view(charlie_view) == "[Un aparté a eu lieu]"


def test_aside_revelation_with_participants():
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
        payload={
            "reveal_level": REVEAL_EVENT_AND_PARTICIPANTS,
            "reveal_participants": ["alice", "benjamin", "charlie"],
        },
    )
    charlie_view = ParticipantView(transcript, "charlie")
    charlie_view.apply_event(1)
    assert render_view(charlie_view) == "[Un aparté a eu lieu avec : MJ Alice, Benjamin, Charlie]"


def test_document_annotations_rendering():
    # octroi et révocation : annotations sur l'événement principal en cours
    transcript = make_transcript()
    transcript.add_document(
        Document(id="lettre", content="Cher ami...", metadata={"title": "Lettre du port"})
    )
    transcript.add_locution("alice", "Voici la lettre du port.")
    transcript.add_annotation(
        0,
        Annotation(
            type=AnnotationType.DOCUMENT_GRANT,
            author="alice",
            visibility=transcript.all_participant_ids,
            position=6,
            payload={"document_id": "lettre", "participants": ["charlie", "david"]},
        ),
    )
    transcript.add_silence()
    transcript.extend_silence(1, 10)
    transcript.add_annotation(
        1,
        Annotation(
            type=AnnotationType.DOCUMENT_REVOKE,
            author="alice",
            visibility=transcript.all_participant_ids,
            position=5,
            payload={"document_id": "lettre", "participants": ["david"]},
        ),
    )
    view = ParticipantView(transcript, "charlie")
    view.apply_event(0)
    view.apply_event(1)
    rendered = render_view(view)
    assert rendered.startswith("[MJ Alice parle]")
    assert '[Le document "Lettre du port" est remis à : Charlie, David]' in rendered
    assert '[Le document "Lettre du port" est retiré à : David]' in rendered
    assert "[Silence 1.0 s]" in rendered


def test_presentation_is_swappable():
    transcript = make_transcript()
    transcript.add_silence()
    transcript.extend_silence(0, 41)
    view = view_of(transcript, "charlie")
    custom = TextFormat(silence="[silence {seconds:.1f} s]")
    assert render_view(view, custom) == "[silence 4.1 s]"


def test_truncated_locution_renders_only_projected_part():
    transcript = make_transcript()
    transcript.add_locution("charlie", "J'aime les chatons")
    view = view_of(transcript, "david")
    view.extend_locution(2)
    assert render_view(view) == "[Charlie parle] J'aime"
