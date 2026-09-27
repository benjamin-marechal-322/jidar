import pytest

from jidar.transcript.model import (
    REVEAL_EVENT_AND_PARTICIPANTS,
    REVEAL_EVENT_ONLY,
    REVEAL_NONE,
    AnnotationType,
    EventType,
    Marker,
    Participant,
    ParticipantRole,
    Transcript,
)
from jidar.transcript.presentation import render_view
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
    # la présentation lit la map d'annotations vivante, filtrée par la
    # visibilité du participant au moment du rendu (A.4, A.17) — les
    # annotations s'affichent quand le présent de la vue a diffusé leur tick.
    transcript = make_transcript()
    transcript.add_locution("charlie", "Un long discours sur les yeux.")
    transcript.add_annotation(
        AnnotationType.ASIDE_REQUEST,
        "benjamin",
        frozenset({"benjamin", "alice"}),
    )
    transcript.add_annotation(
        AnnotationType.HAND_RAISE,
        "david",
        transcript.all_participant_ids,
    )

    def rendered(participant_id):
        view = make_view(transcript, participant_id)
        view.extend_locution(len(transcript.event(0).ticks))
        return render_view(view)

    assert rendered("david") == (
        "[Charlie parle] Un long discours sur les yeux. [David lève la main]"
    )
    assert rendered("benjamin") == (
        "[Charlie parle] Un long discours sur les yeux. "
        "[Benjamin demande un aparté] [David lève la main]"
    )
    assert rendered("charlie") == (
        "[Charlie parle] Un long discours sur les yeux. [David lève la main]"
    )


def test_parallel_invisible_annotations_are_isolated_per_author():
    transcript = make_transcript()
    transcript.add_locution("charlie", "Un très long discours aujourd'hui.")
    transcript.add_annotation(
        AnnotationType.ASIDE_REQUEST,
        "benjamin",
        frozenset({"benjamin", "alice"}),
    )
    transcript.add_annotation(
        AnnotationType.ASIDE_REQUEST,
        "david",
        frozenset({"david", "alice"}),
    )
    base = "[Charlie parle] Un très long discours aujourd'hui."

    def rendered(participant_id):
        view = make_view(transcript, participant_id)
        view.extend_locution(len(transcript.event(0).ticks))
        return render_view(view)

    assert rendered("benjamin") == (
        f"{base} [Benjamin demande un aparté]"
    )
    assert rendered("david") == (
        f"{base} [David demande un aparté]"
    )
    assert rendered("charlie") == base
    # le MJ, explicitement inclus dans les deux visibilités, voit les deux,
    # ordonnées par auteur (A.17)
    assert rendered("alice") == (
        f"{base} [Benjamin demande un aparté] [David demande un aparté]"
    )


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
    # la troncature avance le présent de la vue : l'annotation du tick 1
    # n'est rendue que tant que le présent la dépasse (A.4, A.17).
    transcript = make_transcript()
    transcript.add_locution("charlie", "J'aime")
    transcript.add_annotation(
        AnnotationType.HAND_RAISE,
        "david",
        transcript.all_participant_ids,
    )  # dernier tick dérivé de « J'aime » : 1
    transcript.extend_locution(" les chatons")
    view = make_view(transcript, "david")
    view.extend_locution(7)
    assert render_view(view) == "[Charlie parle] J'aime [David lève la main] les chatons"
    view.truncate_to(Marker(event_index=0, tick=1))  # présent sur le tick 1
    assert render_view(view) == "[Charlie parle] J"
    assert view.locution_text_up_to(0) == "J"


def test_annotation_added_after_projection_appears_at_present():
    # l'annotation est lue vivement sur l'événement : ajoutée après la
    # projection, elle apparaît dès que le présent de la vue atteint le tick
    # suivant (A.17) — plus de snapshot à la projection.
    transcript = make_transcript()
    transcript.add_locution("charlie", "J'aime")
    view = make_view(transcript, "david")
    view.extend_locution(1)
    assert render_view(view) == "[Charlie parle] J"
    transcript.add_annotation(
        AnnotationType.HAND_RAISE,
        "david",
        transcript.all_participant_ids,
    )  # dernier tick dérivé de « J'aime » : 1
    assert render_view(view) == "[Charlie parle] J"  # présent au tick 1 : pas encore
    view.extend_locution(2)
    assert render_view(view) == "[Charlie parle] J'aime [David lève la main]"


def test_silence_advances_and_extension_reports_duration():
    transcript = make_transcript()
    silence = transcript.add_silence()
    assert silence.duration_ticks == 0
    transcript.extend_silence(3)
    view = make_view(transcript, "david")
    view.advance_silence(3)
    assert view.silence_elapsed_ticks(0) == 3
    assert view.marker() == Marker(event_index=0, tick=3)

    transcript.extend_silence(41)
    extended_view = make_view(transcript, "david")
    extended_view.advance_silence(44)
    assert extended_view.silence_elapsed_ticks(0) == 44  # durée accumulée totale


def test_advance_silence_beyond_accumulated_silence_rejected():
    transcript = make_transcript()
    transcript.add_silence()
    transcript.extend_silence(5)
    view = make_view(transcript, "david")
    with pytest.raises(ValueError):
        view.advance_silence(6)


def test_silence_elapsed_follows_present_not_accumulated():
    # le silence affiche le présent (marqueur), pas la durée accumulée :
    # l'extension du transcript ne déplace pas le présent de la vue (A.13).
    transcript = make_transcript()
    transcript.add_silence()
    transcript.extend_silence(41)
    view = make_view(transcript, "david")
    view.advance_silence(41)
    assert view.silence_elapsed_ticks(0) == 41
    transcript.extend_silence(9)
    assert view.silence_elapsed_ticks(0) == 41  # le présent de la vue ne bouge pas


def test_silence_elapsed_ignores_unprojected_speculation():
    # le silence est le dernier événement projeté de la vue : la spéculation
    # non projetée du transcript ne fait pas basculer la durée en « finale »
    # (A.15) — c'est la dernière projection de la vue qui décide.
    transcript = make_transcript()
    transcript.add_silence()
    transcript.extend_silence(41)
    transcript.add_locution("charlie", "Bonjour.")  # spéculation non projetée
    view = make_view(transcript, "david")
    view.advance_silence(3)
    assert view.silence_elapsed_ticks(0) == 3


def test_frozen_silence_elapsed_is_final_duration():
    transcript = make_transcript()
    transcript.add_silence()
    transcript.extend_silence(41)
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


def test_silence_annotation_rendered_by_visibility():
    # la présentation lit la map d'annotations vivante du silence, filtrée
    # par la visibilité au rendu (A.4, A.17) ; l'annotation reste au tick
    # 5 quand la durée continue de croître.
    transcript = make_transcript()
    transcript.add_silence()
    transcript.extend_silence(6)
    transcript.add_annotation(
        AnnotationType.HAND_RAISE,
        "david",
        frozenset({"david", "alice"}),
    )  # dernier tick dérivé de la durée accumulée : 5
    transcript.extend_silence(4)
    view = ParticipantView(transcript, "david")
    view.apply_event(0)
    view.advance_silence(6)
    assert render_view(view) == "[Silence 0.6 s] [David lève la main]"
    charlie_view = ParticipantView(transcript, "charlie")
    charlie_view.apply_event(0)
    charlie_view.advance_silence(10)
    assert render_view(charlie_view) == "[Silence 1.0 s]"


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
    transcript.extend_locution(" les chatons")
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
    transcript.extend_locution(" les chatons")
    assert view.marker() == Marker(event_index=0, tick=2)
    assert view.locution_text_up_to(0) == "J'aime"


def test_view_extend_ops_reject_empty_view():
    # état vide : les opérations de la vue sont refusées explicitement
    # (ValueError), pas par IndexError (A.17).
    transcript = make_transcript()
    view = ParticipantView(transcript, "david")
    with pytest.raises(ValueError):
        view.extend_locution(1)
    with pytest.raises(ValueError):
        view.advance_silence(1)
    with pytest.raises(ValueError):
        view.truncate_to(Marker(event_index=0, tick=0))


def test_view_present_is_monotonic_except_truncation():
    # le présent de la vue ne recule pas (fail-closed, A.17) : la seule
    # exception est la troncature au marqueur (coupure de locution, I.4).
    transcript = make_transcript()
    transcript.add_locution("charlie", "J'aime les chatons")
    view = make_view(transcript, "david")
    view.extend_locution(5)
    with pytest.raises(ValueError):
        view.extend_locution(2)
    view.truncate_to(Marker(event_index=0, tick=2))
    assert view.locution_text_up_to(0) == "J'aime"

    silence_transcript = make_transcript()
    silence_transcript.add_silence()
    silence_transcript.extend_silence(10)
    silence_view = make_view(silence_transcript, "david")
    silence_view.advance_silence(6)
    with pytest.raises(ValueError):
        silence_view.advance_silence(3)
