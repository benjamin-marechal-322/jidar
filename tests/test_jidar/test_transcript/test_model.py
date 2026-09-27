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
    assert transcript.event(0).duration_ticks == 20


def test_extend_silence_only_on_last_event():
    # discipline de pile (A.17) : on n'étend que le dernier événement —
    # l'événement suivant fige le silence, quel que soit le présent.
    transcript = make_transcript()
    transcript.add_silence()
    transcript.extend_silence(0, 20)
    transcript.add_locution("charlie", "Bonjour.")
    with pytest.raises(ValueError):
        transcript.extend_silence(0, 30)
    assert transcript.event(0).duration_ticks == 20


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
    event = transcript.add_locution("charlie", "J'accepte qu'on me bande les yeux.")
    last_tick = len(event.ticks) - 1
    annotation = transcript.add_annotation(
        0,
        AnnotationType.ASIDE_REQUEST,
        "benjamin",
        frozenset({"benjamin", "alice"}),
        last_tick,
    )
    assert event.annotations == {last_tick: [annotation]}
    assert transcript.event(0).annotations == {last_tick: [annotation]}


def test_annotation_only_on_last_tick():
    # une action à un instant invalide tout ce qui suit : l'annotation se
    # place sur le dernier tick de l'événement (A.17) — le moteur supprime
    # d'abord le contenu qui suit le tick d'insertion (delete_after).
    transcript = make_transcript()
    transcript.add_silence()
    transcript.extend_silence(0, 10)  # 10 ticks : dernier tick 9
    for position in (-1, 0, 8):
        with pytest.raises(ValueError):
            transcript.add_annotation(
                0,
                AnnotationType.HAND_RAISE,
                "david",
                frozenset({"david", "alice"}),
                position,
            )
    annotation = transcript.add_annotation(
        0,
        AnnotationType.HAND_RAISE,
        "david",
        frozenset({"david", "alice"}),
        9,
    )
    assert transcript.event(0).annotations == {9: [annotation]}


def test_annotation_on_silence_with_tick_offset():
    transcript = make_transcript()
    transcript.add_silence()
    transcript.extend_silence(0, 10)
    annotation = transcript.add_annotation(
        0,
        AnnotationType.HAND_RAISE,
        "david",
        frozenset({"david", "alice"}),
        9,  # dernier tick du silence (durée 10)
    )
    assert transcript.event(0).annotations == {9: [annotation]}


def test_annotation_on_silence_requires_accumulated_duration():
    # la position est le dernier tick : avec une durée 0, aucun tick n'est
    # atteint et l'annotation est refusée ; après accumulation, elle est
    # autorisée au tick de la durée (A.15, A.17).
    transcript = make_transcript()
    transcript.add_silence()
    with pytest.raises(ValueError):
        transcript.add_annotation(
            0,
            AnnotationType.HAND_RAISE,
            "david",
            frozenset({"david", "alice"}),
            99,  # durée 0 : aucun instant atteint
        )
    transcript.extend_silence(0, 100)
    annotation = transcript.add_annotation(
        0,
        AnnotationType.HAND_RAISE,
        "david",
        frozenset({"david", "alice"}),
        99,
    )
    assert transcript.event(0).annotations == {99: [annotation]}


def test_annotation_position_bounds():
    transcript = make_transcript()
    transcript.add_locution("charlie", "Bonjour.")  # 3 ticks : dernier tick 2
    for position in (-1, 8):
        with pytest.raises(ValueError):
            transcript.add_annotation(
                0,
                AnnotationType.HAND_RAISE,
                "charlie",
                frozenset({"charlie", "alice", "benjamin", "david"}),
                position,
            )


def test_annotation_rejects_non_last_event():
    transcript = make_transcript()
    transcript.add_locution("charlie", "J'aime les chatons")
    transcript.add_locution("david", "J'aime les chiens")
    with pytest.raises(ValueError):
        transcript.add_annotation(
            0,
            AnnotationType.HAND_RAISE,
            "david",
            frozenset({"david", "alice"}),
            len(transcript.event(0).ticks) - 1,
        )
    annotation = transcript.add_annotation(
        1,
        AnnotationType.HAND_RAISE,
        "charlie",
        frozenset({"charlie", "alice"}),
        len(transcript.event(1).ticks) - 1,
    )
    assert transcript.event(1).annotations == {len(transcript.event(1).ticks) - 1: [annotation]}


def test_annotations_can_share_a_position():
    # deux actions concurrentes sur le même tick : le module n'impose aucune
    # borne au nombre d'annotations par position — l'arbitrage des actions
    # concurrentes est un point du moteur (A.17).
    transcript = make_transcript()
    transcript.add_locution("charlie", "Un long discours.")
    last_tick = len(transcript.event(0).ticks) - 1
    first = transcript.add_annotation(
        0,
        AnnotationType.HAND_RAISE,
        "david",
        frozenset({"david", "alice"}),
        last_tick,
    )
    second = transcript.add_annotation(
        0,
        AnnotationType.ASIDE_REQUEST,
        "benjamin",
        frozenset({"benjamin", "alice"}),
        last_tick,
    )
    assert transcript.event(0).annotations == {last_tick: [first, second]}


def test_annotation_on_instantaneous_event_is_rejected():
    transcript = make_transcript()
    transcript.add_event(EventType.ASIDE_START, payload={"participants": ["alice"]})
    with pytest.raises(ValueError):
        transcript.add_annotation(
            0,
            AnnotationType.HAND_RAISE,
            "charlie",
            frozenset({"charlie", "alice"}),
            0,
        )


def test_annotation_visibility_must_fit_host_event():
    # la visibilité de l'annotation est bornée par celle de l'événement
    # hôte : un aparté secret n'est pas perçu par un tiers (I.2, I.8).
    transcript = make_transcript()
    transcript.add_locution(
        "charlie", "Un aparté secret.", visibility=frozenset({"alice", "benjamin"})
    )
    with pytest.raises(ValueError):
        transcript.add_annotation(
            0,
            AnnotationType.HAND_RAISE,
            "benjamin",
            frozenset({"benjamin", "david"}),  # david ne perçoit pas l'événement
            len(transcript.event(0).ticks) - 1,
        )


def test_annotation_author_must_perceive_it():
    transcript = make_transcript()
    transcript.add_locution("charlie", "Un aparté secret.")
    with pytest.raises(ValueError):
        transcript.add_annotation(
            0,
            AnnotationType.ASIDE_REQUEST,
            "benjamin",
            frozenset({"alice"}),  # l'auteur ne perçoit pas sa propre annotation
            len(transcript.event(0).ticks) - 1,
        )


def test_documents_are_stored_separately_and_referenced():
    # l'octroi d'un document est une annotation (I.2) portant document_id et
    # destinataires dans son payload ; le document lui-même reste stocké à part.
    transcript = make_transcript()
    document = Document(id="lettre", content="Cher ami...", metadata={"title": "Lettre du port"})
    transcript.add_document(document)
    locution = transcript.add_locution("alice", "Voici la lettre.")
    annotation = transcript.add_annotation(
        0,
        AnnotationType.DOCUMENT_GRANT,
        "alice",
        transcript.all_participant_ids,
        len(locution.ticks) - 1,
        payload={"document_id": "lettre", "participants": ["charlie", "david"]},
    )
    assert transcript.documents == {"lettre": document}
    assert transcript.document("lettre").content == "Cher ami..."
    assert locution.annotations == {len(locution.ticks) - 1: [annotation]}
    assert annotation.payload["document_id"] == "lettre"


def test_document_annotation_requires_registered_document():
    # l'annotation de document référence un document enregistré : le contrôle
    # a lieu à l'ajout (fail fast), pas au rendu (KeyError différé).
    transcript = make_transcript()
    transcript.add_locution("alice", "Voici la lettre.")
    last_tick = len(transcript.event(0).ticks) - 1
    with pytest.raises(ValueError):
        transcript.add_annotation(
            0,
            AnnotationType.DOCUMENT_GRANT,
            "alice",
            transcript.all_participant_ids,
            last_tick,
            payload={"participants": ["charlie"]},  # document_id manquant
        )
    with pytest.raises(ValueError):
        transcript.add_annotation(
            0,
            AnnotationType.DOCUMENT_REVOKE,
            "alice",
            transcript.all_participant_ids,
            last_tick,
            payload={"document_id": "inexistante", "participants": ["charlie"]},
        )
    transcript.add_document(Document(id="lettre", content="Cher ami..."))
    transcript.add_annotation(
        0,
        AnnotationType.DOCUMENT_GRANT,
        "alice",
        transcript.all_participant_ids,
        last_tick,
        payload={"document_id": "lettre", "participants": ["charlie"]},
    )
    assert len(transcript.event(0).annotations) == 1


def test_annotations_never_carry_annotations():
    # structurelle : une Annotation ne porte ni son rattachement ni sa
    # position — la position est la clé de la map de l'événement (A.17).
    fields = Annotation.__dataclass_fields__
    assert "annotations" not in fields
    assert "position" not in fields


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
    # l'annotation du dernier tick de l'événement tronqué est conservée :
    # son tick k (1) est strictement inférieur au nombre de ticks gardés (2).
    transcript = make_transcript()
    transcript.add_locution("charlie", "J'aime")
    annotation = transcript.add_annotation(
        0,
        AnnotationType.HAND_RAISE,
        "david",
        frozenset({"david", "alice"}),
        1,  # dernier tick de « J'aime »
    )
    transcript.extend_locution(0, " les chatons")
    assert transcript.event(0).annotations == {1: [annotation]}
    transcript.delete_after(Marker(event_index=0, tick=2))
    assert transcript.event(0).text == "J'aime"
    assert transcript.event(0).annotations == {1: [annotation]}


def test_delete_after_drops_annotations_beyond_cut():
    # l'annotation du tick coupé est jetée : k (6) n'est pas strictement
    # inférieur au nombre de ticks gardés (1).
    transcript = make_transcript()
    transcript.add_locution("charlie", "J'aime les chatons")
    transcript.add_annotation(
        0,
        AnnotationType.HAND_RAISE,
        "david",
        frozenset({"david", "alice"}),
        6,  # dernier tick
    )
    transcript.delete_after(Marker(event_index=0, tick=1))
    assert transcript.event(0).text == "J"
    assert transcript.event(0).annotations == {}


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


def test_extend_locution_keeps_stable_cuts_of_finished_words():
    # les coupures des mots terminés (suivis d'un espace) sont invariantes.
    transcript = make_transcript()
    locution = transcript.add_locution("charlie", "Il va")
    ticks_before = locution.ticks
    transcript.extend_locution(0, " partir")
    assert locution.ticks[: len(ticks_before)] == ticks_before
    assert len(locution.ticks) > len(ticks_before)


def test_extend_locution_updates_derived_durations():
    # la locution s'étend tant qu'elle est la dernière ; les durées dérivées
    # reflètent la longueur finale.
    transcript = make_transcript()
    locution = transcript.add_locution("charlie", "Ok.")
    duration_before = transcript.event_tick_count(locution)
    transcript.extend_locution(0, " super")
    assert transcript.event_tick_count(locution) > duration_before
    transcript.add_silence()
    assert transcript.absolute_tick(1) == len(locution.ticks)
    assert transcript.absolute_tick(1) > duration_before


def test_extend_locution_rejects_chunk_without_leading_space():
    # contrat de frontière de mot (A.17) : un chunk commence par un espace —
    # un mot coupé à mi-mot n'est pas une extension, c'est la fin de la
    # locution (le moteur tamponne le mot incomplet, phase 2).
    transcript = make_transcript()
    transcript.add_locution("charlie", "J'ai 12")
    with pytest.raises(ValueError):
        transcript.extend_locution(0, "34")
    assert transcript.event(0).text == "J'ai 12"


def test_extend_locution_rejects_blank_chunk():
    transcript = make_transcript()
    transcript.add_locution("charlie", "Bonjour.")
    with pytest.raises(ValueError):
        transcript.extend_locution(0, " ")


def test_extend_locution_only_on_last_event():
    # discipline de pile (A.17) : on n'étend que le dernier événement du
    # transcript — pour prolonger une locution dépassée, le moteur supprime
    # d'abord le contenu qui suit (delete_after), phase 2.
    transcript = make_transcript()
    transcript.add_locution("charlie", "J'aime")
    transcript.add_locution("david", "Salut.")
    with pytest.raises(ValueError):
        transcript.extend_locution(0, " les chatons")
    assert transcript.event(0).text == "J'aime"
    transcript.extend_locution(1, " les chatons")
    assert transcript.event(1).text == "Salut. les chatons"


def test_extend_locution_number_complete_in_chunk():
    # le convertisseur de nombres opère sur le chunk, qui ne contient jamais
    # de numéro coupé (contrat de frontière de mot, A.17) : la conversion a
    # lieu une fois, sur le numéro entier.
    class WholeNumberConverter:
        def convert(self, number: str, context: str) -> str:
            return f"({number})"

    transcript = Transcript(make_participants(), number_converter=WholeNumberConverter())
    locution = transcript.add_locution("charlie", "J'ai")
    assert locution.text == "J'ai"
    transcript.extend_locution(0, " 1234")
    assert locution.text == "J'ai (1234)"


def test_extend_locution_number_context_is_preceding_text():
    # le contexte du convertisseur est le texte normalisé précédant le
    # chunk plus le chunk — jamais les mots suivants, qui n'existent pas
    # encore en production incrémentale (A.17).
    class ContextConverter:
        def __init__(self):
            self.contexts = []

        def convert(self, number: str, context: str) -> str:
            self.contexts.append(context)
            return f"({number})"

    converter = ContextConverter()
    transcript = Transcript(make_participants(), number_converter=converter)
    transcript.add_locution("charlie", "Le code")
    transcript.extend_locution(0, " est 1234")
    assert transcript.event(0).text == "Le code est (1234)"
    assert converter.contexts == ["Le code est 1234"]


def test_extend_locution_at_present_boundary_still_allowed():
    # l'extension ne dépend que de la discipline de pile : le présent peut
    # être à la fin même de l'événement — c'est la frontière de production,
    # la génération continue (III.1, A.15, A.17).
    transcript = make_transcript()
    locution = transcript.add_locution("charlie", "Bonjour.")
    transcript.commit_to(Marker(event_index=0, tick=len(locution.ticks)))
    transcript.extend_locution(0, " tout le monde")
    assert transcript.event(0).text == "Bonjour. tout le monde"
