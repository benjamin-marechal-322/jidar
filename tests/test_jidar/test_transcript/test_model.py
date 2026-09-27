import pytest

from jidar.transcript.model import (
    Annotation,
    AnnotationType,
    Document,
    EventType,
    Marker,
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


def test_silence_duration_accumulates_by_extension():
    transcript = make_transcript()
    silence = transcript.add_silence()
    assert silence.duration_ticks == 0  # la durée démarre à 0, pas à None (A.15)
    transcript.extend_silence(0, 41)
    assert silence.duration_ticks == 41
    transcript.extend_silence(0, 9)
    assert silence.duration_ticks == 50


def test_extend_silence_validation():
    transcript = make_transcript()
    transcript.add_silence()
    with pytest.raises(ValueError):
        transcript.extend_silence(0, 0)  # incrément nul
    with pytest.raises(ValueError):
        transcript.extend_silence(0, -3)  # incrément négatif
    transcript.extend_silence(0, 20)
    transcript.add_locution("charlie", "Bonjour.")  # spéculation après : autorisé
    transcript.commit_to(Marker(event_index=1, tick=1))  # présent strictement au-delà
    with pytest.raises(ValueError):
        transcript.extend_silence(0, 30)  # gelé : le présent a dépassé le silence


def test_extend_silence_rejects_non_silence():
    transcript = make_transcript()
    transcript.add_locution("charlie", "Hello.")
    with pytest.raises(ValueError):
        transcript.extend_silence(0, 5)


def test_cannot_add_event_after_zero_duration_silence():
    # un silence sans durée est la frontière de production : il doit être le
    # dernier événement du transcript — la simulation a fixé sa durée pour
    # positionner tout événement suivant (A.15).
    transcript = make_transcript()
    transcript.add_silence()
    with pytest.raises(ValueError):
        transcript.add_locution("charlie", "Bonjour.")
    with pytest.raises(ValueError):
        transcript.add_silence()
    with pytest.raises(ValueError):
        transcript.add_event(EventType.ASIDE_START, payload={"participants": ["alice"]})
    transcript.extend_silence(0, 5)
    transcript.add_locution("charlie", "Bonjour.")  # après accumulation : ok


def test_add_locution_rejects_empty_text():
    # une locution a toujours une durée (points de coupure de son texte) :
    # une locution vide serait une « locution sans durée » (A.15).
    transcript = make_transcript()
    with pytest.raises(ValueError):
        transcript.add_locution("charlie", "")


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
    transcript.extend_silence(0, 10)
    annotation = Annotation(
        type=AnnotationType.HAND_RAISE,
        author="david",
        visibility=frozenset({"david", "alice"}),
        position=4,
    )
    transcript.add_annotation(0, annotation)
    assert transcript.event(0).annotations == [annotation]


def test_annotation_on_silence_bounded_by_accumulated_duration():
    # la borne est la durée accumulée : on ne positionne pas une annotation à
    # un instant pas encore arrivé (A.15).
    transcript = make_transcript()
    transcript.add_silence()
    with pytest.raises(ValueError):
        transcript.add_annotation(
            0,
            Annotation(
                type=AnnotationType.HAND_RAISE,
                author="david",
                visibility=frozenset({"david", "alice"}),
                position=99,  # durée 0 : aucun instant atteint
            ),
        )
    transcript.extend_silence(0, 100)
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
    transcript.extend_silence(0, 10)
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


def test_document_annotation_requires_registered_document():
    # l'annotation de document référence un document enregistré : le contrôle
    # a lieu à l'ajout (fail fast), pas au rendu (KeyError différé).
    transcript = make_transcript()
    transcript.add_locution("alice", "Voici la lettre.")
    with pytest.raises(ValueError):
        transcript.add_annotation(
            0,
            Annotation(
                type=AnnotationType.DOCUMENT_GRANT,
                author="alice",
                visibility=transcript.all_participant_ids,
                position=1,
                payload={"participants": ["charlie"]},  # document_id manquant
            ),
        )
    with pytest.raises(ValueError):
        transcript.add_annotation(
            0,
            Annotation(
                type=AnnotationType.DOCUMENT_REVOKE,
                author="alice",
                visibility=transcript.all_participant_ids,
                position=1,
                payload={"document_id": "inexistante", "participants": ["charlie"]},
            ),
        )
    transcript.add_document(Document(id="lettre", content="Cher ami..."))
    transcript.add_annotation(
        0,
        Annotation(
            type=AnnotationType.DOCUMENT_GRANT,
            author="alice",
            visibility=transcript.all_participant_ids,
            position=1,
            payload={"document_id": "lettre", "participants": ["charlie"]},
        ),
    )
    assert len(transcript.event(0).annotations) == 1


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
    transcript.extend_silence(1, 10)
    transcript.add_locution("david", "Ok.")
    assert transcript.absolute_tick(0) == 0
    assert transcript.absolute_tick(1) == len(first.ticks)
    assert transcript.absolute_tick(2) == len(first.ticks) + 10
    assert transcript.absolute_tick(3) == len(first.ticks) + 10 + 1


def test_event_tick_count_by_type():
    transcript = make_transcript()
    locution = transcript.add_locution("charlie", "J'aime les chatons")
    silence = transcript.add_silence()
    assert transcript.event_tick_count(silence) == 0  # aucune durée accumulée
    transcript.extend_silence(1, 5)
    assert transcript.event_tick_count(silence) == 5
    aside = transcript.add_event(EventType.ASIDE_START, payload={"participants": ["alice"]})
    assert transcript.event_tick_count(locution) == len(locution.ticks)
    assert transcript.event_tick_count(aside) == 1


def test_present_starts_before_first_event():
    transcript = make_transcript()
    assert transcript.present == Marker(event_index=-1, tick=0)


def test_commit_to_advances_present():
    transcript = make_transcript()
    transcript.add_locution("charlie", "J'aime les chatons")
    transcript.commit_to(Marker(event_index=0, tick=3))
    assert transcript.present == Marker(event_index=0, tick=3)


def test_commit_to_is_monotonic():
    transcript = make_transcript()
    transcript.add_locution("charlie", "J'aime les chatons")
    transcript.commit_to(Marker(event_index=0, tick=3))
    with pytest.raises(ValueError):
        transcript.commit_to(Marker(event_index=0, tick=1))  # reculer
    with pytest.raises(ValueError):
        transcript.commit_to(Marker(event_index=-1, tick=0))  # reculer au début


def test_commit_to_rejects_marker_outside_content():
    transcript = make_transcript()
    transcript.add_locution("charlie", "Bonjour.")
    with pytest.raises(ValueError):
        transcript.commit_to(Marker(event_index=5, tick=0))  # événement inconnu
    with pytest.raises(ValueError):
        transcript.commit_to(Marker(event_index=0, tick=99))  # au-delà du contenu
    with pytest.raises(ValueError):
        transcript.commit_to(Marker(event_index=0, tick=-1))  # tick négatif


def test_commit_to_inside_silence_bounded_by_accumulated_duration():
    transcript = make_transcript()
    transcript.add_silence()
    transcript.extend_silence(0, 5)
    transcript.commit_to(Marker(event_index=0, tick=5))
    with pytest.raises(ValueError):
        transcript.commit_to(Marker(event_index=0, tick=7))  # au-delà de l'accumulé
    # présent à la frontière exacte : la durée peut encore croître (A.15)
    transcript.extend_silence(0, 3)
    transcript.commit_to(Marker(event_index=0, tick=8))


def test_delete_after_truncates_containing_event_and_drops_tail():
    transcript = make_transcript()
    transcript.add_locution("charlie", "J'aime les chatons")
    transcript.add_locution("david", "J'aime les chiens")
    transcript.add_locution("alice", "J'aime les chats")
    transcript.delete_after(Marker(event_index=1, tick=2))
    assert len(transcript) == 2
    assert transcript.event(0).text == "J'aime les chatons"
    assert transcript.event(1).text == "J'aime"
    assert transcript.event(1).ticks == ["J", "'aime"]


def test_delete_after_marker_at_event_start_drops_the_event():
    transcript = make_transcript()
    transcript.add_locution("charlie", "Bonjour.")
    transcript.add_locution("david", "Salut.")
    transcript.add_locution("alice", "Bonsoir.")
    transcript.delete_after(Marker(event_index=1, tick=0))
    assert len(transcript) == 1
    assert transcript.event(0).text == "Bonjour."
    assert transcript.present == Marker(event_index=-1, tick=0)


def test_delete_after_keeps_annotations_before_cut():
    transcript = make_transcript()
    transcript.add_locution("charlie", "J'aime les chatons")
    annotation = Annotation(
        type=AnnotationType.HAND_RAISE,
        author="david",
        visibility=frozenset({"david", "alice"}),
        position=1,
    )
    transcript.add_annotation(0, annotation)
    transcript.delete_after(Marker(event_index=0, tick=2))
    assert transcript.event(0).text == "J'aime"
    assert transcript.event(0).annotations == [annotation]


def test_delete_after_drops_annotations_beyond_cut():
    transcript = make_transcript()
    transcript.add_locution("charlie", "J'aime les chatons")
    transcript.add_annotation(
        0,
        Annotation(
            type=AnnotationType.HAND_RAISE,
            author="david",
            visibility=frozenset({"david", "alice"}),
            position=9,  # au-delà de la borne du tick 2 (position 6)
        ),
    )
    transcript.delete_after(Marker(event_index=0, tick=2))
    assert transcript.event(0).annotations == []


def test_delete_after_truncates_silence_duration():
    transcript = make_transcript()
    transcript.add_silence()
    transcript.extend_silence(0, 10)
    transcript.add_locution("charlie", "Bonjour.")
    transcript.delete_after(Marker(event_index=0, tick=4))
    assert transcript.event(0).duration_ticks == 4
    assert len(transcript) == 1


def test_delete_after_rejects_committed_content():
    transcript = make_transcript()
    transcript.add_locution("charlie", "J'aime les chatons")
    transcript.commit_to(Marker(event_index=0, tick=3))
    with pytest.raises(ValueError):
        transcript.delete_after(Marker(event_index=0, tick=1))  # avant le présent
    transcript.delete_after(Marker(event_index=0, tick=3))  # au présent : autorisé
    assert transcript.event(0).text == "J'aime l"


def test_delete_after_normalizes_present_when_boundary_event_dropped():
    # le présent exactement au marqueur, si l'événement du marqueur est
    # supprimé, est réexprimé à la même position absolue : la fin de
    # l'événement précédent.
    transcript = make_transcript()
    transcript.add_locution("charlie", "Bonjour.")
    transcript.add_locution("david", "Salut.")
    transcript.commit_to(Marker(event_index=0, tick=3))  # "Bonjour." : 3 ticks
    transcript.delete_after(Marker(event_index=1, tick=0))
    assert len(transcript) == 1
    assert transcript.present == Marker(event_index=0, tick=3)


def test_delete_after_drops_entire_speculation():
    transcript = make_transcript()
    transcript.add_locution("charlie", "Bonjour.")
    transcript.add_silence()
    transcript.delete_after(Marker(event_index=-1, tick=0))
    assert len(transcript) == 0
    assert transcript.present == Marker(event_index=-1, tick=0)


def test_extend_locution_recomputes_text_and_cuts():
    transcript = make_transcript()
    locution = transcript.add_locution("charlie", "J'aime")
    transcript.extend_locution(0, " les chatons")
    assert locution.text == "J'aime les chatons"
    assert locution.ticks == ["J", "'aime", " l", "es", " ch", "at", "ons"]


def test_extend_locution_renormalizes_across_the_seam():
    # la normalisation porte sur le texte brut complet : un numéro coupé
    # entre deux extensions est reconstruit avant conversion.
    class WholeNumberConverter:
        def convert(self, number: str, context: str) -> str:
            return f"({number})"

    transcript = Transcript(make_participants(), number_converter=WholeNumberConverter())
    locution = transcript.add_locution("charlie", "J'ai 12")
    assert locution.text == "J'ai (12)"
    transcript.extend_locution(0, "34")
    assert locution.text == "J'ai (1234)"


def test_extend_locution_keeps_stable_cuts_of_finished_words():
    # les coupures des mots terminés (suivis d'un espace) sont invariantes.
    transcript = make_transcript()
    locution = transcript.add_locution("charlie", "Il va")
    ticks_before = locution.ticks
    transcript.extend_locution(0, " partir")
    assert locution.ticks[: len(ticks_before)] == ticks_before
    assert len(locution.ticks) > len(ticks_before)


def test_extend_locution_updates_derived_durations():
    # la locution s'étend tant qu'elle est la dernière ; l'événement suivant
    # la fige et les durées dérivées reflètent la longueur finale.
    transcript = make_transcript()
    locution = transcript.add_locution("charlie", "Ok.")
    duration_before = transcript.event_tick_count(locution)
    transcript.extend_locution(0, " super")
    assert transcript.event_tick_count(locution) > duration_before
    transcript.add_silence()
    assert transcript.absolute_tick(1) == len(locution.ticks)
    assert transcript.absolute_tick(1) > duration_before


def test_extend_locution_rejects_empty_text():
    transcript = make_transcript()
    transcript.add_locution("charlie", "Bonjour.")
    with pytest.raises(ValueError):
        transcript.extend_locution(0, "")


def test_extend_locution_frozen_once_present_passes():
    # l'extension est possible tant que le présent n'a pas dépassé l'événement ;
    # le gel découle de la position du présent, pas de la séquence (A.14).
    transcript = make_transcript()
    transcript.add_locution("charlie", "Bonjour.")
    transcript.add_locution("david", "Salut.")
    transcript.extend_locution(0, " tout le monde")  # présent à (-1, 0) : zone de production
    transcript.commit_to(Marker(event_index=1, tick=1))  # présent strictement au-delà
    with pytest.raises(ValueError):
        transcript.extend_locution(0, " encore")  # le présent a dépassé l'événement 0


def test_extend_locution_at_present_boundary_still_allowed():
    # à la frontière exacte (présent == fin de l'événement), l'événement reste
    # extensible : c'est la frontière de production — le moteur a diffusé
    # jusqu'à la fin du contenu généré et la génération continue (III.1, A.15).
    transcript = make_transcript()
    transcript.add_locution("charlie", "Bonjour.")
    transcript.add_locution("david", "Salut.")
    transcript.commit_to(Marker(event_index=0, tick=len(transcript.event(0).ticks)))
    transcript.extend_locution(0, " tout le monde")  # autorisé : non dépassé


def test_extend_locution_frozen_by_present_not_by_sequence():
    # l'ajout d'un événement suivant ne gèle pas la locution : la spéculation
    # peut la suivre. Seul le présent gèle (A.14).
    transcript = make_transcript()
    transcript.add_locution("charlie", "Bonjour.")
    transcript.add_silence()
    transcript.extend_locution(0, " tout le monde")  # encore extensible : présent avant
    transcript.extend_silence(1, 2)
    transcript.commit_to(Marker(event_index=1, tick=1))  # présent dans le silence
    with pytest.raises(ValueError):
        transcript.extend_locution(0, " encore")  # gelé : présent strictement au-delà
