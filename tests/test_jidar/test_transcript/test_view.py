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
    view.apply_event(0, transcript.event(0))
    return view


def test_visible_event_is_projected():
    transcript = make_transcript()
    transcript.add_locution("charlie", "Bonjour.")
    view = ParticipantView(transcript, "david")
    assert view.apply_event(0, transcript.event(0)) is True
    assert len(view.events) == 1
    assert view.events[0] is transcript.event(0)


def test_invisible_event_is_not_projected():
    # la vue est dense : l'événement invisible occupe son slot (la position
    # est l'index du transcript) mais n'y porte aucune donnée (A.21).
    transcript = make_transcript()
    transcript.add_locution(
        "charlie", "Un secret.", visibility=frozenset({"charlie", "alice"})
    )
    view = ParticipantView(transcript, "david")
    assert view.apply_event(0, transcript.event(0)) is False
    assert view.events == [None]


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


def test_truncate_noop_when_view_entirely_before_cut():
    # le marqueur est strictement au-delà du préfixe de la vue : la vue est
    # entièrement avant la coupure — la troncature est un no-op, la vue et
    # son présent sont inchangés (A.21).
    transcript = make_transcript()
    transcript.add_locution("charlie", "Bonjour.")
    view = make_view(transcript, "david")
    view.extend_locution(1)
    transcript.add_locution("david", "Salut.")  # événement 1 : non projeté
    transcript.delete_after(Marker(event_index=1, tick=1))
    view.truncate_to(Marker(event_index=1, tick=1))  # no-op
    assert view.marker() == Marker(event_index=0, tick=1)
    assert view.locution_text_up_to(0) == "B"


def test_truncate_rejected_when_view_beyond_cut():
    # le marqueur est strictement avant le dernier slot de la vue : la vue
    # porterait du contenu au-delà de la coupure — incohérent, refusé (A.21).
    transcript = make_transcript()
    transcript.add_locution("charlie", "Bonjour.")
    transcript.add_locution("david", "Salut.")
    view = ParticipantView(transcript, "david")
    view.apply_event(0, transcript.event(0))
    view.apply_event(1, transcript.event(1))
    view.extend_locution(1)
    with pytest.raises(ValueError):
        view.truncate_to(Marker(event_index=0, tick=1))


def test_multi_hole_view_uses_transcript_indices():
    # trous multiples : les slots 0 et 4 sont portés, 1-3 sont vides (un
    # aparté invisible de David) — les index sont ceux du transcript, le
    # marqueur du moteur s'applique tel quel (A.21).
    transcript = make_transcript()
    transcript.add_locution("charlie", "Bonjour.")  # ev0 : visible
    aside_ids = frozenset({"alice", "benjamin"})
    transcript.add_event(
        EventType.ASIDE_START,
        visibility=aside_ids,
        payload={"participants": ["alice", "benjamin"]},
    )  # ev1 : invisible
    transcript.add_locution(
        "alice", "Parlons en aparté.", visibility=aside_ids
    )  # ev2 : invisible
    transcript.add_event(
        EventType.ASIDE_END,
        visibility=aside_ids,
        payload={"reveal_level": REVEAL_NONE},
    )  # ev3 : invisible, sans révélation
    transcript.add_locution("david", "Et vous ?")  # ev4 : visible
    view = ParticipantView(transcript, "david")
    assert view.apply_event(0, transcript.event(0)) is True
    view.extend_locution(len(transcript.event(0).ticks))
    assert view.marker() == Marker(event_index=0, tick=len(transcript.event(0).ticks))
    # fenêtre de régression (A.21) : après diffusion complète de ev0,
    # l'apply d'un événement invisible avance le marqueur sur l'index du
    # transcript de l'événement appliqué, sans le rendre.
    for index in (1, 2, 3, 4):
        assert view.apply_event(index, transcript.event(index)) is (index == 4)
        assert view.marker() == Marker(event_index=index, tick=0)
    assert [e is not None for e in view.events] == [True, False, False, False, True]
    view.extend_locution(1)
    assert view.marker() == Marker(event_index=4, tick=1)
    view.truncate_to(Marker(event_index=4, tick=1))  # marqueur du moteur tel quel
    event_4 = transcript.event(4)
    assert view.locution_text_up_to(4) == event_4.text[: event_4.cuts[0]]
    assert view.locution_text_up_to(0) == transcript.event(0).text


def test_truncate_rejected_when_cut_event_not_projected():
    # le marqueur pointe sur le dernier slot de la vue, mais ce slot est
    # vide (événement invisible) : la vue n'a aucun contenu de l'événement
    # coupé — la troncature est refusée explicitement (A.21).
    transcript = make_transcript()
    transcript.add_locution("charlie", "Bonjour.")
    aside_ids = frozenset({"alice", "benjamin"})
    transcript.add_event(
        EventType.ASIDE_START,
        visibility=aside_ids,
        payload={"participants": ["alice", "benjamin"]},
    )
    view = ParticipantView(transcript, "david")
    view.apply_event(0, transcript.event(0))
    view.extend_locution(1)
    view.apply_event(1, transcript.event(1))  # invisible : slot vide
    assert view.marker() == Marker(event_index=1, tick=0)
    with pytest.raises(ValueError):
        view.truncate_to(Marker(event_index=1, tick=1))


def test_apply_event_requires_contiguous_prefix():
    # la vue est un préfixe contigu du transcript : l'index doit suivre la
    # position, jamais la sauter (A.21).
    transcript = make_transcript()
    transcript.add_locution("charlie", "Bonjour.")
    transcript.add_locution("david", "Salut.")
    view = ParticipantView(transcript, "david")
    with pytest.raises(ValueError):
        view.apply_event(1, transcript.event(1))
    view.apply_event(0, transcript.event(0))
    with pytest.raises(ValueError):
        view.apply_event(2, transcript.event(1))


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
    silence = transcript.add_silence(3)
    assert silence.duration_ticks == 3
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
    transcript.add_silence(5)
    view = make_view(transcript, "david")
    with pytest.raises(ValueError):
        view.advance_silence(6)


def test_silence_elapsed_follows_present_not_accumulated():
    # le silence affiche le présent (marqueur), pas la durée accumulée :
    # l'extension du transcript ne déplace pas le présent de la vue (A.13).
    transcript = make_transcript()
    transcript.add_silence(41)
    view = make_view(transcript, "david")
    view.advance_silence(41)
    assert view.silence_elapsed_ticks(0) == 41
    transcript.extend_silence(9)
    assert view.silence_elapsed_ticks(0) == 41  # le présent de la vue ne bouge pas


def test_silence_elapsed_ignores_unprojected_speculation():
    # le silence porte le présent de la vue : la spéculation non projetée du
    # transcript ne fait pas basculer la durée en « finale » (A.15) — c'est
    # la dernière projection de la vue qui décide.
    transcript = make_transcript()
    transcript.add_silence(41)
    transcript.add_locution("charlie", "Bonjour.")  # spéculation non projetée
    view = make_view(transcript, "david")
    view.advance_silence(3)
    assert view.silence_elapsed_ticks(0) == 3


def test_frozen_silence_elapsed_is_final_duration():
    transcript = make_transcript()
    transcript.add_silence(41)
    transcript.add_locution("charlie", "Bonjour.")
    view = make_view(transcript, "david")
    view.apply_event(1, transcript.event(1))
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
    benjamin_view.apply_event(0, transcript.event(0))
    benjamin_view.apply_event(1, transcript.event(1))
    assert len(benjamin_view.events) == 2

    david_view = ParticipantView(transcript, "david")
    assert david_view.apply_event(0, transcript.event(0)) is False
    # le présent traverse les slots vides sans les rendre (I.8) : le
    # marqueur est à l'index du transcript de l'événement appliqué (A.21).
    assert david_view.marker() == Marker(event_index=0, tick=0)
    assert david_view.apply_event(1, transcript.event(1)) is False
    assert david_view.events == [None, None]
    assert david_view.marker() == Marker(event_index=1, tick=0)


def test_revelation_levels_for_absent_participants():
    aside_ids = frozenset({"alice", "benjamin"})

    def check(level, stored):
        transcript = make_transcript()
        transcript.add_event(
            EventType.ASIDE_START,
            visibility=aside_ids,
            payload={"participants": ["alice", "benjamin"]},
        )
        transcript.add_event(
            EventType.ASIDE_END,
            visibility=aside_ids,
            payload={
                "reveal_level": level,
                "reveal_participants": ["alice", "benjamin", "charlie"],
            },
        )
        view = ParticipantView(transcript, "david")
        assert view.apply_event(0, transcript.event(0)) is False
        assert view.apply_event(1, transcript.event(1)) is stored
        assert view.events[0] is None
        if stored:
            assert view.events[1] is transcript.event(1)
        else:
            assert view.events[1] is None
        return view

    check(REVEAL_NONE, False)
    view_only = check(REVEAL_EVENT_ONLY, True)
    assert view_only.events[1].payload["reveal_level"] == REVEAL_EVENT_ONLY
    view_all = check(REVEAL_EVENT_AND_PARTICIPANTS, True)
    assert view_all.events[1].payload["reveal_level"] == REVEAL_EVENT_AND_PARTICIPANTS


def test_view_marker_starts_before_any_event():
    transcript = make_transcript()
    view = ParticipantView(transcript, "david")
    assert view.marker() == Marker(event_index=-1, tick=0)


def test_view_uses_transcript_index_space_with_invisible_event():
    # événement invisible (ev0 du transcript) + événement visible (ev1 du
    # transcript) : la vue est dense — le slot 0 est vide, l'événement
    # visible porte l'index du transcript : le marqueur et la troncature
    # reçoivent le marqueur du moteur tel quel, sans conversion (A.21).
    transcript = make_transcript()
    aside_ids = frozenset({"alice", "benjamin"})
    transcript.add_event(
        EventType.ASIDE_START,
        visibility=aside_ids,
        payload={"participants": ["alice", "benjamin"]},
    )
    transcript.add_locution("charlie", "Bonjour.")
    view = ParticipantView(transcript, "david")
    assert view.apply_event(0, transcript.event(0)) is False
    assert view.apply_event(1, transcript.event(1)) is True
    assert view.events[0] is None
    assert view.marker() == Marker(event_index=1, tick=0)
    view.extend_locution(1)
    assert view.marker() == Marker(event_index=1, tick=1)
    view.truncate_to(Marker(event_index=1, tick=1))
    assert view.locution_text_up_to(1) == "B"


def test_silence_annotation_rendered_by_visibility():
    # la présentation lit la map d'annotations vivante du silence, filtrée
    # par la visibilité au rendu (A.4, A.17) ; l'annotation reste au tick
    # 5 quand la durée continue de croître.
    transcript = make_transcript()
    transcript.add_silence(6)
    transcript.add_annotation(
        AnnotationType.HAND_RAISE,
        "david",
        frozenset({"david", "alice"}),
    )  # dernier tick dérivé de la durée : 5
    transcript.extend_silence(4)
    view = make_view(transcript, "david")
    view.advance_silence(6)
    assert render_view(view) == "[Silence 0.6 s] [David lève la main]"
    charlie_view = ParticipantView(transcript, "charlie")
    charlie_view.apply_event(0, transcript.event(0))
    charlie_view.advance_silence(10)
    assert render_view(charlie_view) == "[Silence 1.0 s]"


def test_reveal_marker_keeps_transcript_index():
    # le marqueur de révélation (aside_end invisible) porte l'index du
    # transcript de l'événement, pas un index dense de la vue (A.21).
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
    assert view.apply_event(0, transcript.event(0)) is False
    assert view.apply_event(1, transcript.event(1)) is True
    assert view.events == [None, transcript.event(1)]
    assert view.marker() == Marker(event_index=1, tick=0)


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
    silence_transcript.add_silence(10)
    silence_view = make_view(silence_transcript, "david")
    silence_view.advance_silence(6)
    with pytest.raises(ValueError):
        silence_view.advance_silence(3)
