from jidar.transcript.model import (
    REVEAL_EVENT_AND_PARTICIPANTS,
    REVEAL_EVENT_ONLY,
    AnnotationType,
    Document,
    EventType,
    Marker,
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
    transcript.add_locution("charlie", "J'accepte qu'on me bande les yeux")
    transcript.add_annotation(
        AnnotationType.ASIDE_REQUEST,
        "benjamin",
        frozenset({"benjamin", "alice"}),
    )
    transcript.extend_locution(" mais pas qu'on me lie les mains.")
    return transcript


def view_of(transcript, participant_id):
    # la vue reçoit le premier événement et le diffuse entièrement : le
    # présent démarre au tick 0 du projeté (fail-closed, A.17), la
    # présentation ne rend que les ticks diffusés.
    view = ParticipantView(transcript, participant_id)
    view.apply_event(0, transcript.event(0))
    event = transcript.event(0)
    if event.type is EventType.LOCUTION:
        view.extend_locution(len(event.ticks))
    else:
        view.advance_silence(event.duration_ticks)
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
    transcript.add_silence(41)
    view = view_of(transcript, "charlie")
    assert render_view(view) == "[Silence 4.1 s]"


def test_silence_marker_grows_with_present():
    # flux synchrone (A.13) : le moteur pilote extend_silence et
    # advance_silence en même temps.
    transcript = make_transcript()
    transcript.add_silence(1)
    view = view_of(transcript, "charlie")
    transcript.extend_silence(3)
    view.advance_silence(1)
    assert render_view(view) == "[Silence 0.1 s]"
    view.advance_silence(3)
    assert render_view(view) == "[Silence 0.3 s]"


def test_silence_annotation_marker():
    # le segment est généré (durée + annotation du dernier tick) puis
    # projeté ; l'annotation s'affiche quand le présent du silence la
    # dépasse (A.17).
    transcript = make_transcript()
    transcript.add_silence(3)
    transcript.add_annotation(
        AnnotationType.HAND_RAISE,
        "david",
        transcript.all_participant_ids,
    )  # dernier tick dérivé du silence : 2
    view = view_of(transcript, "david")
    view.advance_silence(3)
    assert render_view(view) == "[Silence 0.3 s] [David lève la main]"


def test_hand_raise_annotation():
    # l'action invalide tout ce qui suit : la main est levée au dernier tick
    # diffusé, la locution se prolonge après (I.4, A.17).
    transcript = make_transcript()
    transcript.add_locution("charlie", "Un")
    transcript.add_annotation(
        AnnotationType.HAND_RAISE,
        "david",
        transcript.all_participant_ids,
    )  # dernier tick dérivé de « Un » : 0
    transcript.extend_locution(" long discours.")
    view = view_of(transcript, "david")
    assert render_view(view) == "[Charlie parle] Un [David lève la main] long discours."


def test_hand_lower_annotation():
    # I.7, A.22 : la main ne se baisse que levée — le lever précède le
    # baisser, les deux rattachés au même tick.
    transcript = make_transcript()
    transcript.add_locution("charlie", "Un")
    transcript.add_annotation(
        AnnotationType.HAND_RAISE,
        "david",
        transcript.all_participant_ids,
    )
    transcript.add_annotation(
        AnnotationType.HAND_LOWER,
        "david",
        transcript.all_participant_ids,
    )  # dernier tick dérivé de « Un » : 0
    transcript.extend_locution(" long discours.")
    view = view_of(transcript, "david")
    assert (
        render_view(view)
        == "[Charlie parle] Un [David lève la main] [David baisse la main] long discours."
    )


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
        alice_view.apply_event(index, transcript.event(index))
    assert (
        render_view(alice_view)
        == "[Aparté : MJ Alice, Benjamin] [Benjamin quitte l'aparté] [Fin d'aparté]"
    )

    charlie_view = ParticipantView(transcript, "charlie")
    for index in range(3):
        charlie_view.apply_event(index, transcript.event(index))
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
    charlie_view.apply_event(0, transcript.event(0))  # invisible : slot vide
    charlie_view.apply_event(1, transcript.event(1))  # révélation : slot porté
    assert render_view(charlie_view) == "[Un aparté a eu lieu avec : MJ Alice, Benjamin, Charlie]"


def test_document_annotations_rendering():
    # octroi et révocation : annotations sur l'événement principal en cours
    transcript = make_transcript()
    transcript.add_document(
        Document(id="lettre", content="Cher ami...", metadata={"title": "Lettre du port"})
    )
    transcript.add_locution("alice", "Voici la lettre")
    transcript.add_annotation(
        AnnotationType.DOCUMENT_GRANT,
        "alice",
        transcript.all_participant_ids,
        payload={"document_id": "lettre", "participants": ["charlie", "david"]},
    )
    transcript.extend_locution(" du port.")
    transcript.add_silence(6)
    transcript.add_annotation(
        AnnotationType.DOCUMENT_REVOKE,
        "alice",
        transcript.all_participant_ids,
        payload={"document_id": "lettre", "participants": ["david"]},
    )  # dernier tick dérivé de la durée : 5
    transcript.extend_silence(4)
    view = ParticipantView(transcript, "charlie")
    view.apply_event(0, transcript.event(0))
    view.extend_locution(len(transcript.event(0).ticks))
    view.apply_event(1, transcript.event(1))
    view.advance_silence(10)
    rendered = render_view(view)
    assert rendered.startswith("[MJ Alice parle]")
    assert '[Le document "Lettre du port" est remis à : Charlie, David]' in rendered
    assert '[Le document "Lettre du port" est retiré à : David]' in rendered
    assert "[Silence 1.0 s]" in rendered


def test_presentation_is_swappable():
    transcript = make_transcript()
    transcript.add_silence(41)
    view = view_of(transcript, "charlie")
    custom = TextFormat(silence="[silence {seconds:.1f} s]")
    assert render_view(view, custom) == "[silence 4.1 s]"


def test_truncated_locution_renders_only_projected_part():
    transcript = make_transcript()
    transcript.add_locution("charlie", "J'aime les chatons")
    view = view_of(transcript, "david")
    view.truncate_to(Marker(event_index=0, tick=2))  # coupure (I.4)
    assert render_view(view) == "[Charlie parle] J'aime"


def test_projected_event_renders_nothing_at_tick_zero():
    # fail-closed (A.17, A.21) : un événement projeté mais sans tick diffusé
    # ne rend rien — avant la refonte A.21, le texte complet était rendu
    # (cas latent de `cuts[-1]` au tick 0).
    transcript = make_transcript()
    transcript.add_locution("charlie", "J'aime les chatons")
    view = ParticipantView(transcript, "david")
    view.apply_event(0, transcript.event(0))
    assert render_view(view) == ""


def test_absent_participant_view_frozen_during_aside():
    # un absent d'un aparté ne perçoit rien en temps réel (I.8) : les slots
    # vides de l'aparté ne rendent rien, et le marqueur de révélation
    # s'insère à la place de l'aparté tout entier (A.21) — l'événement
    # suivant, projeté mais non diffusé, ne rend rien non plus (fail-closed).
    transcript = make_transcript()
    aside_ids = frozenset({"alice", "benjamin"})
    transcript.add_locution("charlie", "Bonjour.")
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
    transcript.add_locution("david", "Et vous ?")
    view = ParticipantView(transcript, "david")
    view.apply_event(0, transcript.event(0))
    view.extend_locution(len(transcript.event(0).ticks))
    for index in (1, 2, 3):
        view.apply_event(index, transcript.event(index))
    assert render_view(view) == "[Charlie parle] Bonjour. [Un aparté a eu lieu]"
