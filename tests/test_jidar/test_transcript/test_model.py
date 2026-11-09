import pytest

from jidar.transcript.cut_points import cut_points
from jidar.transcript.model import (
    INITIAL_STATE,
    Annotation,
    AnnotationType,
    Document,
    Event,
    EventType,
    GameState,
    Marker,
    Participant,
    ParticipantRole,
    Transcript,
)
from test_jidar.test_transcript.helpers import make_participants, make_transcript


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
    assert event.cuts == (1, 6, 8, 10, 13, 15, 18)  # bornes des ticks fermés (conception 2.1)
    assert event.duration_ticks == 7  # durée unifiée : nombre de ticks (conception 2.1)
    assert event.start_tick == 0


def test_events_are_ordered_and_indexed():
    transcript = make_transcript()
    first = transcript.add_locution("charlie", "Bonsoir.")
    second = transcript.add_silence(1)
    assert len(transcript) == 2
    assert transcript.events[0] is first
    assert transcript.events[1] is second
    assert transcript.event(1) is second


def test_visibility_defaults_to_everyone():
    transcript = make_transcript()
    event = transcript.add_silence(1)
    assert event.visibility == transcript.all_participant_ids


def test_visibility_can_be_restricted():
    transcript = make_transcript()
    event = transcript.add_locution(
        "alice", "Un secret.", visibility=frozenset({"alice", "benjamin"})
    )
    assert event.visibility == frozenset({"alice", "benjamin"})


def test_aside_events_are_visible_to_all():
    # spec I.8 : l'aparté est transparent — ses événements sont visibles de
    # tous ; une visibilité restreinte est refusée.
    transcript = make_transcript()
    with pytest.raises(ValueError):
        transcript.add_event(
            EventType.ASIDE_START,
            visibility=frozenset({"alice", "benjamin"}),
            payload={"participants": ["alice", "benjamin"]},
        )
    start = transcript.add_event(
        EventType.ASIDE_START,
        visibility=transcript.all_participant_ids,
        payload={"participants": ["alice", "benjamin"]},
    )
    assert start.visibility == transcript.all_participant_ids


def test_silence_duration_accumulates_by_extension():
    transcript = make_transcript()
    silence = transcript.add_silence(41)
    assert silence.duration_ticks == 41  # durée initiale strictement positive (conception 2.1)
    transcript.extend_silence(9)
    assert silence.duration_ticks == 50


def test_extend_silence_validation():
    transcript = make_transcript()
    transcript.add_silence(5)
    with pytest.raises(ValueError):
        transcript.extend_silence(0)  # incrément nul
    with pytest.raises(ValueError):
        transcript.extend_silence(-3)  # incrément négatif
    transcript.extend_silence(20)
    assert transcript.event(0).duration_ticks == 25


def test_extend_silence_rejects_non_silence():
    # pas d'index d'événement : l'opération porte sur le dernier événement —
    # un dernier événement qui n'est pas un silence est refusé (conception 2.4).
    transcript = make_transcript()
    transcript.add_locution("charlie", "Hello.")
    with pytest.raises(ValueError):
        transcript.extend_silence(5)


def test_add_silence_requires_positive_duration():
    # conception 2.1 : la durée initiale d'un silence est strictement positive.
    transcript = make_transcript()
    with pytest.raises(ValueError):
        transcript.add_silence(0)
    with pytest.raises(ValueError):
        transcript.add_silence(-5)


def test_add_event_rejects_silence():
    # conception 2.1 : les silences passent par add_silence (durée initiale), comme
    # les locutions par add_locution.
    transcript = make_transcript()
    with pytest.raises(ValueError):
        transcript.add_event(EventType.SILENCE)


def test_add_locution_rejects_empty_text():
    # une locution a toujours une durée (points de coupure de son texte) :
    # une locution vide serait une « locution sans durée » (conception 2.4).
    transcript = make_transcript()
    with pytest.raises(ValueError):
        transcript.add_locution("charlie", "")


def test_annotation_on_locution():
    transcript = make_transcript()
    event = transcript.add_locution("charlie", "J'accepte qu'on me bande les yeux.")
    last_tick = len(event.ticks) - 1
    annotation = transcript.add_annotation(
        AnnotationType.ASIDE_REQUEST,
        "benjamin",
        frozenset({"benjamin", "alice"}),
    )
    assert event.annotations == {last_tick: [annotation]}
    assert transcript.event(0).annotations == {last_tick: [annotation]}


def test_annotation_on_silence_with_tick_offset():
    transcript = make_transcript()
    transcript.add_silence(10)
    annotation = transcript.add_annotation(
        AnnotationType.HAND_RAISE,
        "david",
        frozenset({"david", "alice"}),
    )
    assert transcript.event(0).annotations == {9: [annotation]}  # dernier tick dérivé (durée 10)


def test_annotation_on_silence_stays_at_insertion_tick():
    # la position est dérivée du dernier tick au moment de l'insertion :
    # elle reste au tick d'insertion quand la durée continue de croître
    # (conception 2.4) ; plus de rejet « silence sans durée » — la durée est
    # strictement positive dès la création (conception 2.1).
    transcript = make_transcript()
    transcript.add_silence(1)
    annotation = transcript.add_annotation(
        AnnotationType.HAND_RAISE,
        "david",
        frozenset({"david", "alice"}),
    )
    assert transcript.event(0).annotations == {0: [annotation]}
    transcript.extend_silence(99)
    assert transcript.event(0).annotations == {0: [annotation]}
    assert transcript.event(0).duration_ticks == 100


def test_annotations_can_share_a_position():
    # deux actions concurrentes sur le même tick : le module n'impose aucune
    # borne au nombre d'annotations par position — l'arbitrage des actions
    # concurrentes est un point du moteur (conception 2.4).
    transcript = make_transcript()
    transcript.add_locution("charlie", "Un long discours.")
    last_tick = len(transcript.event(0).ticks) - 1
    first = transcript.add_annotation(
        AnnotationType.HAND_RAISE,
        "david",
        frozenset({"david", "alice"}),
    )
    second = transcript.add_annotation(
        AnnotationType.ASIDE_REQUEST,
        "benjamin",
        frozenset({"benjamin", "alice"}),
    )
    assert transcript.event(0).annotations == {last_tick: [first, second]}


def test_annotation_on_instantaneous_event_is_rejected():
    transcript = make_transcript()
    transcript.add_event(EventType.ASIDE_START, payload={"participants": ["alice"]})
    with pytest.raises(ValueError):
        transcript.add_annotation(
            AnnotationType.HAND_RAISE,
            "charlie",
            frozenset({"charlie", "alice"}),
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
            AnnotationType.HAND_RAISE,
            "benjamin",
            frozenset({"benjamin", "david"}),  # david ne perçoit pas l'événement
        )


def test_annotation_author_must_perceive_it():
    transcript = make_transcript()
    transcript.add_locution("charlie", "Un aparté secret.")
    with pytest.raises(ValueError):
        transcript.add_annotation(
            AnnotationType.ASIDE_REQUEST,
            "benjamin",
            frozenset({"alice"}),  # l'auteur ne perçoit pas sa propre annotation
        )


def test_documents_are_stored_separately_and_referenced():
    # l'octroi d'un document est une annotation (I.2) portant document_id et
    # destinataires dans son payload ; le document lui-même reste stocké à part.
    transcript = make_transcript()
    document = Document(id="lettre", content="Cher ami...", metadata={"title": "Lettre du port"})
    transcript.add_document(document)
    locution = transcript.add_locution("alice", "Voici la lettre.")
    annotation = transcript.add_annotation(
        AnnotationType.DOCUMENT_GRANT,
        "alice",
        transcript.all_participant_ids,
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
    with pytest.raises(ValueError):
        transcript.add_annotation(
            AnnotationType.DOCUMENT_GRANT,
            "alice",
            transcript.all_participant_ids,
            payload={"participants": ["charlie"]},  # document_id manquant
        )
    with pytest.raises(ValueError):
        transcript.add_annotation(
            AnnotationType.DOCUMENT_REVOKE,
            "alice",
            transcript.all_participant_ids,
            payload={"document_id": "inexistante", "participants": ["charlie"]},
        )
    transcript.add_document(Document(id="lettre", content="Cher ami..."))
    transcript.add_annotation(
        AnnotationType.DOCUMENT_GRANT,
        "alice",
        transcript.all_participant_ids,
        payload={"document_id": "lettre", "participants": ["charlie"]},
    )
    assert len(transcript.event(0).annotations) == 1


def test_annotations_never_carry_annotations():
    # structurelle : une Annotation ne porte ni son rattachement ni sa
    # position — la position est la clé de la map de l'événement (conception 2.4).
    fields = Annotation.__dataclass_fields__
    assert "annotations" not in fields
    assert "position" not in fields


def test_absolute_tick_is_stored_prefix_sum():
    # conception 2.1 : start_tick est stocké à l'insertion en O(1), et reste égal à la
    # somme préfixe des durées des événements précédents.
    transcript = make_transcript()
    first = transcript.add_locution("charlie", "J'aime les chatons")  # 7 ticks
    transcript.add_silence(10)
    transcript.add_locution("david", "Ok.")  # 1 tick
    transcript.add_silence(4)
    assert transcript.absolute_tick(0) == 0
    assert transcript.absolute_tick(1) == len(first.ticks)
    assert transcript.absolute_tick(2) == len(first.ticks) + 10
    assert transcript.absolute_tick(3) == len(first.ticks) + 10 + 1


def test_marker_lexicographic_order():
    # conception 2.1 : ordre total lexicographique sur (event_index, tick) — il reflète
    # l'ordre absolu des positions, chaque événement ayant une durée >= 1.
    assert Marker(event_index=-1, boundary=0) < Marker(event_index=0, boundary=0)
    assert Marker(event_index=0, boundary=0) < Marker(event_index=0, boundary=3)
    assert Marker(event_index=0, boundary=3) < Marker(event_index=1, boundary=0)
    assert Marker(event_index=0, boundary=3) <= Marker(event_index=0, boundary=3)
    assert not (Marker(event_index=0, boundary=3) < Marker(event_index=0, boundary=3))
    assert Marker(event_index=0, boundary=3) > Marker(event_index=-1, boundary=0)
    assert Marker(event_index=0, boundary=3) != Marker(event_index=0, boundary=4)
    assert hash(Marker(event_index=0, boundary=3)) == hash(Marker(event_index=0, boundary=3))
    with pytest.raises(TypeError):
        Marker(event_index=0, boundary=0) < (0, 0)  # hors Marker


def test_duration_ticks_invariant_positive():
    # conception 2.1 : durée strictement positive sur tout événement, après ajout,
    # extension et troncature (les trois types).
    transcript = make_transcript()
    locution = transcript.add_locution("charlie", "J'aime les chatons")
    assert locution.duration_ticks == len(locution.ticks)
    transcript.extend_locution(" super")
    assert locution.duration_ticks == len(locution.ticks)
    silence = transcript.add_silence(10)
    aside = transcript.add_event(EventType.ASIDE_START, payload={"participants": ["alice"]})
    assert silence.duration_ticks == 10
    assert aside.duration_ticks == 1
    transcript.delete_after(Marker(event_index=1, boundary=4))
    assert silence.duration_ticks == 4
    for event in transcript.events:
        assert event.duration_ticks >= 1


def test_locution_duration_ticks_synced_with_ticks():
    # conception 2.1 : sur une locution, duration_ticks == len(ticks) à chaque
    # opération — ajout, extension, troncature.
    transcript = make_transcript()
    locution = transcript.add_locution("charlie", "J'aime")
    assert locution.duration_ticks == len(locution.ticks)
    transcript.extend_locution(" les chatons")
    assert locution.duration_ticks == len(locution.ticks)
    transcript.delete_after(Marker(event_index=0, boundary=2))
    assert locution.duration_ticks == len(locution.ticks) == 2


def test_start_tick_invariant_across_mutations():
    # conception 2.1 : start_tick est stocké à l'insertion en O(1) et reste égal à la
    # somme préfixe des durées des événements précédents — sous la
    # discipline de pile (conception 2.4), les mutations ne touchent que le dernier
    # événement, ou tronquent un événement et suppriment la suite : les
    # positions des événements restants ne bougent jamais.
    transcript = make_transcript()
    first = transcript.add_locution("charlie", "J'aime les chatons")  # 7 ticks
    silence = transcript.add_silence(10)
    second = transcript.add_locution("david", "Ok.")  # 1 tick
    assert first.start_tick == 0
    assert silence.start_tick == len(first.ticks)
    assert second.start_tick == len(first.ticks) + silence.duration_ticks
    # extension du dernier événement : les positions précédentes ne bougent
    transcript.extend_locution(" super")
    assert silence.start_tick == len(first.ticks)
    assert second.start_tick == len(first.ticks) + silence.duration_ticks
    # troncature d'un événement intermédiaire : la suite est supprimée, les
    # start_ticks restants valent toujours la somme préfixe
    transcript.delete_after(Marker(event_index=1, boundary=4))
    assert len(transcript) == 2
    assert silence.duration_ticks == 4
    assert silence.start_tick == len(transcript.event(0).ticks)
    assert transcript.absolute_tick(1) == silence.start_tick
    # troncature du premier événement : tout le reste est supprimé
    transcript.delete_after(Marker(event_index=0, boundary=2))
    assert len(transcript) == 1
    assert first.start_tick == 0
    assert first.duration_ticks == 2


def test_event_tick_count_by_type():
    # conception 2.1 : event_tick_count == duration_ticks stockée (O(1), plus de
    # matérialisation des ticks).
    transcript = make_transcript()
    locution = transcript.add_locution("charlie", "J'aime les chatons")
    silence = transcript.add_silence(5)
    assert transcript.event_tick_count(silence) == 5  # durée initiale
    transcript.extend_silence(5)
    assert transcript.event_tick_count(silence) == 10
    aside = transcript.add_event(EventType.ASIDE_START, payload={"participants": ["alice"]})
    assert transcript.event_tick_count(locution) == len(locution.ticks)
    assert transcript.event_tick_count(aside) == 1


def test_present_starts_before_first_event():
    transcript = make_transcript()
    assert transcript.present == Marker(event_index=-1, boundary=0)


def test_commit_to_advances_present():
    transcript = make_transcript()
    transcript.add_locution("charlie", "J'aime les chatons")
    transcript.commit_to(Marker(event_index=0, boundary=3))
    assert transcript.present == Marker(event_index=0, boundary=3)


def test_commit_to_is_monotonic():
    transcript = make_transcript()
    transcript.add_locution("charlie", "J'aime les chatons")
    transcript.commit_to(Marker(event_index=0, boundary=3))
    with pytest.raises(ValueError):
        transcript.commit_to(Marker(event_index=0, boundary=1))  # reculer
    with pytest.raises(ValueError):
        transcript.commit_to(Marker(event_index=-1, boundary=0))  # reculer au début


def test_commit_to_rejects_marker_outside_content():
    transcript = make_transcript()
    transcript.add_locution("charlie", "Bonjour.")
    with pytest.raises(ValueError):
        transcript.commit_to(Marker(event_index=5, boundary=0))  # événement inconnu
    with pytest.raises(ValueError):
        transcript.commit_to(Marker(event_index=0, boundary=99))  # au-delà du contenu
    with pytest.raises(ValueError):
        transcript.commit_to(Marker(event_index=0, boundary=-1))  # tick négatif


def test_commit_to_inside_silence_bounded_by_accumulated_duration():
    transcript = make_transcript()
    transcript.add_silence(5)
    transcript.commit_to(Marker(event_index=0, boundary=5))
    with pytest.raises(ValueError):
        transcript.commit_to(Marker(event_index=0, boundary=7))  # au-delà de l'accumulé
    # présent à la frontière exacte : la durée peut encore croître (conception 2.4)
    transcript.extend_silence(3)
    transcript.commit_to(Marker(event_index=0, boundary=8))


def test_delete_after_truncates_containing_event_and_drops_tail():
    transcript = make_transcript()
    transcript.add_locution("charlie", "J'aime les chatons")
    transcript.add_locution("david", "J'aime les chiens")
    transcript.add_locution("alice", "J'aime les chats")
    transcript.delete_after(Marker(event_index=1, boundary=2))
    assert len(transcript) == 2
    assert transcript.event(0).text == "J'aime les chatons"
    assert transcript.event(1).text == "J'aime"
    assert transcript.event(1).ticks == ["J", "'aime"]


def test_delete_after_marker_at_event_start_drops_the_event():
    transcript = make_transcript()
    transcript.add_locution("charlie", "Bonjour.")
    transcript.add_locution("david", "Salut.")
    transcript.add_locution("alice", "Bonsoir.")
    transcript.delete_after(Marker(event_index=1, boundary=0))
    assert len(transcript) == 1
    assert transcript.event(0).text == "Bonjour."
    # le départ, nommé au début du premier événement (conception 2.7)
    assert transcript.present == Marker(event_index=0, boundary=0)


def test_delete_after_keeps_annotations_before_cut():
    # l'annotation du dernier tick de l'événement tronqué est conservée :
    # son tick k (1) est strictement inférieur au nombre de ticks gardés (2).
    transcript = make_transcript()
    transcript.add_locution("charlie", "J'aime")
    annotation = transcript.add_annotation(
        AnnotationType.HAND_RAISE,
        "david",
        frozenset({"david", "alice"}),
    )  # dernier tick dérivé de « J'aime » : 1
    transcript.extend_locution(" les chatons")
    assert transcript.event(0).annotations == {1: [annotation]}
    transcript.delete_after(Marker(event_index=0, boundary=2))
    assert transcript.event(0).text == "J'aime"
    assert transcript.event(0).annotations == {1: [annotation]}


def test_delete_after_drops_annotations_beyond_cut():
    # l'annotation du tick coupé est jetée : k (6) n'est pas strictement
    # inférieur au nombre de ticks gardés (1).
    transcript = make_transcript()
    transcript.add_locution("charlie", "J'aime les chatons")
    transcript.add_annotation(
        AnnotationType.HAND_RAISE,
        "david",
        frozenset({"david", "alice"}),
    )  # dernier tick dérivé : 6
    transcript.delete_after(Marker(event_index=0, boundary=1))
    assert transcript.event(0).text == "J"
    assert transcript.event(0).annotations == {}


def test_delete_after_truncates_silence_duration():
    transcript = make_transcript()
    transcript.add_silence(10)
    transcript.add_locution("charlie", "Bonjour.")
    transcript.delete_after(Marker(event_index=0, boundary=4))
    assert transcript.event(0).duration_ticks == 4
    assert len(transcript) == 1


def test_delete_after_truncation_of_silence_keeps_positive_duration_or_drops():
    # conception 2.1 : la troncature d'un silence garde une durée >= 1 (tick >= 1) ou
    # supprime l'événement (tick 0) — jamais un silence sans durée.
    transcript = make_transcript()
    transcript.add_silence(5)
    transcript.delete_after(Marker(event_index=0, boundary=1))
    assert len(transcript) == 1
    assert transcript.event(0).duration_ticks == 1
    transcript.delete_after(Marker(event_index=0, boundary=0))
    assert len(transcript) == 0


def test_delete_after_rejects_committed_content():
    transcript = make_transcript()
    transcript.add_locution("charlie", "J'aime les chatons")
    transcript.commit_to(Marker(event_index=0, boundary=3))
    with pytest.raises(ValueError):
        transcript.delete_after(Marker(event_index=0, boundary=1))  # avant le présent
    transcript.delete_after(Marker(event_index=0, boundary=3))  # au présent : autorisé
    assert transcript.event(0).text == "J'aime l"


def test_delete_after_normalizes_present_when_boundary_event_dropped():
    # le présent exactement au marqueur, si l'événement du marqueur est
    # supprimé, est réexprimé à la même position absolue : la fin de
    # l'événement précédent.
    transcript = make_transcript()
    transcript.add_locution("charlie", "Bonjour.")
    transcript.add_locution("david", "Salut.")
    transcript.commit_to(Marker(event_index=0, boundary=3))  # "Bonjour." : 3 ticks
    transcript.delete_after(Marker(event_index=1, boundary=0))
    assert len(transcript) == 1
    assert transcript.present == Marker(event_index=0, boundary=3)


def test_delete_after_drops_entire_speculation():
    transcript = make_transcript()
    transcript.add_locution("charlie", "Bonjour.")
    transcript.add_silence(5)
    transcript.delete_after(Marker(event_index=-1, boundary=0))
    assert len(transcript) == 0
    assert transcript.present == Marker(event_index=-1, boundary=0)


def test_extend_locution_recomputes_text_and_cuts():
    transcript = make_transcript()
    locution = transcript.add_locution("charlie", "J'aime")
    transcript.extend_locution(" les chatons")
    assert locution.text == "J'aime les chatons"
    assert locution.ticks == ["J", "'aime", " l", "es", " ch", "at", "ons"]


def test_extend_locution_keeps_stable_cuts_of_finished_words():
    # les coupures des mots terminés (suivis d'un espace) sont invariantes.
    transcript = make_transcript()
    locution = transcript.add_locution("charlie", "Il va")
    ticks_before = locution.ticks
    transcript.extend_locution(" partir")
    assert locution.ticks[: len(ticks_before)] == ticks_before
    assert len(locution.ticks) > len(ticks_before)


def test_extend_locution_updates_derived_durations():
    # la locution s'étend tant qu'elle est la dernière ; les durées dérivées
    # reflètent la longueur finale.
    transcript = make_transcript()
    locution = transcript.add_locution("charlie", "Ok.")
    duration_before = transcript.event_tick_count(locution)
    transcript.extend_locution(" super")
    assert transcript.event_tick_count(locution) > duration_before
    transcript.add_silence(5)
    assert transcript.absolute_tick(1) == len(locution.ticks)
    assert transcript.absolute_tick(1) > duration_before


def test_extend_locution_rejects_chunk_without_leading_space():
    # contrat de frontière de mot (conception 2.4) : un chunk commence par un espace —
    # un mot coupé à mi-mot n'est pas une extension, c'est la fin de la
    # locution (le moteur tamponne le mot incomplet, phase 2).
    transcript = make_transcript()
    transcript.add_locution("charlie", "J'ai 12")
    with pytest.raises(ValueError):
        transcript.extend_locution("34")
    assert transcript.event(0).text == "J'ai 12"


def test_extend_locution_rejects_blank_chunk():
    transcript = make_transcript()
    transcript.add_locution("charlie", "Bonjour.")
    with pytest.raises(ValueError):
        transcript.extend_locution(" ")


def test_extend_locution_rejects_non_locution():
    # pas d'index d'événement : l'opération porte sur le dernier événement —
    # un dernier événement qui n'est pas une locution est refusé (conception 2.4).
    transcript = make_transcript()
    transcript.add_silence(5)
    with pytest.raises(ValueError):
        transcript.extend_locution(" encore")


def test_extend_locution_number_complete_in_chunk():
    # le convertisseur de nombres opère sur le chunk, qui ne contient jamais
    # de numéro coupé (contrat de frontière de mot, conception 2.4) : la conversion a
    # lieu une fois, sur le numéro entier.
    class WholeNumberConverter:
        def convert(self, number: str, context: str) -> str:
            return f"({number})"

    transcript = Transcript(make_participants(), number_converter=WholeNumberConverter())
    locution = transcript.add_locution("charlie", "J'ai")
    assert locution.text == "J'ai"
    transcript.extend_locution(" 1234")
    assert locution.text == "J'ai (1234)"


def test_extend_locution_number_context_is_preceding_text():
    # le contexte du convertisseur est le texte normalisé précédant le
    # chunk plus le chunk — jamais les mots suivants, qui n'existent pas
    # encore en production incrémentale (conception 2.4).
    class ContextConverter:
        def __init__(self):
            self.contexts = []

        def convert(self, number: str, context: str) -> str:
            self.contexts.append(context)
            return f"({number})"

    converter = ContextConverter()
    transcript = Transcript(make_participants(), number_converter=converter)
    transcript.add_locution("charlie", "Le code")
    transcript.extend_locution(" est 1234")
    assert transcript.event(0).text == "Le code est (1234)"
    assert converter.contexts == ["Le code est 1234"]


def test_extend_locution_at_present_boundary_still_allowed():
    # l'extension ne dépend que de la discipline de pile : le présent peut
    # être à la fin même de l'événement — c'est la frontière de production,
    # la génération continue (III.1, conception 2.4).
    transcript = make_transcript()
    locution = transcript.add_locution("charlie", "Bonjour.")
    transcript.commit_to(Marker(event_index=0, boundary=len(locution.ticks)))
    transcript.extend_locution(" tout le monde")
    assert transcript.event(0).text == "Bonjour. tout le monde"


def test_extend_locution_after_truncation_at_word_boundary():
    # conception 2.2 : une troncature ne laisse jamais une base finissant par un
    # espace (aucun tick n'est un espace seul) — l'extension greffe le chunk
    # directement, sans cas de couture particulier (conception 2.4). Reprise de
    # frontière de mot : « aime oeil » tronqué au tick 1 repart sur « aime ».
    transcript = make_transcript()
    transcript.add_locution("charlie", "aime oeil")
    transcript.delete_after(Marker(event_index=0, boundary=1))
    assert transcript.event(0).text == "aime"
    assert transcript.event(0).cuts == (4,)  # la coupure finale ferme « aime » (conception 2.1)
    transcript.extend_locution(" fin")
    assert transcript.event(0).text == "aime fin"
    assert transcript.event(0).cuts == (4, 6, 8)
    assert transcript.event(0).cuts == (
        *(c.position for c in cut_points(transcript.event(0).text)),
        len(transcript.event(0).text),
    )


def test_locution_cuts_are_closed_tick_boundaries():
    # conception 2.1 : cuts = bornes des ticks fermés — strictement croissantes,
    # dernière == fin du texte, durée == len(cuts) == len(ticks) — après
    # ajout, extension et troncature.
    transcript = make_transcript()
    locution = transcript.add_locution("charlie", "J'aime")
    assert locution.cuts[-1] == len(locution.text)
    assert all(a < b for a, b in zip(locution.cuts, locution.cuts[1:]))
    assert locution.duration_ticks == len(locution.cuts) == len(locution.ticks)
    transcript.extend_locution(" les chatons")
    assert locution.cuts[-1] == len(locution.text)
    assert locution.duration_ticks == len(locution.cuts) == len(locution.ticks)
    transcript.delete_after(Marker(event_index=0, boundary=3))
    assert locution.cuts[-1] == len(locution.text)
    assert locution.duration_ticks == len(locution.cuts) == len(locution.ticks) == 3


def test_extend_locution_seam_at_punctuation_uses_trailing_cut():
    # conception 2.3 : texte précédent terminé par une ponctuation et chunk
    # commençant par une ponctuation — la borne de couture est la borne
    # finale existante, sans cas particulier. L'espace sécable
    # de tête du chunk est un point de coupure (I.4, critère 2) : la
    # coupure finale de la base est exactement la coupure que le
    # single-shot émet à la même position — l'incrémental et le
    # single-shot produisent des coupures identiques (conception 2.4).
    transcript = make_transcript()
    locution = transcript.add_locution("charlie", "Bonjour.")
    seam = locution.cuts[-1]
    assert seam == len(locution.text)
    transcript.extend_locution(" !")
    assert transcript.event(0).text == "Bonjour. !"
    assert transcript.event(0).cuts == (1, 4, 8, 10)
    assert seam in transcript.event(0).cuts
    assert "".join(transcript.event(0).ticks) == "Bonjour. !"
    assert transcript.event(0).cuts[-1] == len(transcript.event(0).text)
    single = make_transcript().add_locution("charlie", "Bonjour. !")
    assert single.cuts == transcript.event(0).cuts


def test_extend_locution_converges_with_single_shot():
    # conception 2.4 : l'incrémental et le single-shot produisent des coupures
    # identiques — la coupure finale de la base est la coupure que le
    # single-shot émet à l'espace séparateur (I.4, critère 2).
    transcript = make_transcript()
    transcript.add_locution("charlie", "Bonjour")
    part, part_cuts = transcript.extend_locution(" !")
    assert part == " !"
    assert part_cuts == (2,)  # strictement positives : pas de coupure de tête
    assert transcript.event(0).cuts == (1, 4, 7, 9)
    assert transcript.event(0).ticks == ["B", "onj", "our", " !"]
    single = make_transcript().add_locution("charlie", "Bonjour !")
    assert single.cuts == transcript.event(0).cuts
    assert single.ticks == transcript.event(0).ticks


def test_non_breaking_space_glues_in_locution():
    # conception 2.3 : le participant qui veut souder écrit l'insécable — « Bonjour ! »
    # d'un seul tenant, aucun tick isolé.
    event = make_transcript().add_locution("charlie", "Bonjour\u00a0!")
    assert event.cuts == (1, 4, 9)
    assert event.ticks == ["B", "onj", "our\u00a0!"]


def test_annotation_position_closes_tick_at_its_boundary():
    # conception 2.1 : l'annotation qui ferme le tick k est posée à sa borne droite
    # cuts[k] — pour le dernier tick d'une locution, c'est la fin du texte
    # (plus de borne implicite) ; l'extension ne déplace pas la borne.
    transcript = make_transcript()
    locution = transcript.add_locution("charlie", "J'aime")
    last_tick = len(locution.ticks) - 1
    annotation = transcript.add_annotation(
        AnnotationType.HAND_RAISE,
        "david",
        frozenset({"david", "alice"}),
    )
    assert transcript.event(0).annotations == {last_tick: [annotation]}
    assert locution.cuts[last_tick] == len(locution.text)
    transcript.extend_locution(" les chatons")
    assert locution.cuts[last_tick] == 6  # la borne du tick 1 est stable (conception 2.4)


def test_extend_ops_reject_empty_transcript():
    # état vide : les opérations de pile et d'annotation sont refusées
    # explicitement (ValueError), pas par IndexError (conception 2.4).
    transcript = make_transcript()
    with pytest.raises(ValueError):
        transcript.extend_locution(" x")
    with pytest.raises(ValueError):
        transcript.extend_silence(1)
    with pytest.raises(ValueError):
        transcript.add_annotation(
            AnnotationType.HAND_RAISE,
            "david",
            frozenset({"david", "alice"}),
        )


# ---------------------------------------------------------------------
# conception 2.6 — l'état du jeu porté par les événements, validation des actions
# ---------------------------------------------------------------------


def test_event_state_is_state_at_event_start():
    # conception 2.6 : event.state est l'état du jeu au début de l'événement, calculé
    # une fois à l'insertion — les annotations ajoutées ensuite à
    # l'événement ne le modifient pas (l'état de début).
    transcript = make_transcript()
    first = transcript.add_locution("charlie", "Bonsoir.")
    assert first.state == INITIAL_STATE
    transcript.add_annotation(
        AnnotationType.HAND_RAISE, "david", transcript.all_participant_ids
    )
    assert first.state == INITIAL_STATE
    second = transcript.add_silence(1)
    assert second.state == GameState(hands_raised=frozenset({"david"}))


def test_event_default_state_is_initial():
    # conception 2.6 : les constructions directes d'événement gardent l'état initial.
    event = Event(
        type=EventType.SILENCE, visibility=frozenset({"alice"}), duration_ticks=1
    )
    assert event.state == INITIAL_STATE


def test_event_states_track_full_sequence():
    # conception 2.6 : le snapshot de l'événement i+1 est l'état après les effets
    # complets de l'événement i — l'effet propre des apartés, les
    # annotations à l'ordre des ticks.
    transcript = make_transcript()
    e0 = transcript.add_locution("charlie", "Bonsoir.")
    transcript.add_annotation(
        AnnotationType.HAND_RAISE, "david", transcript.all_participant_ids
    )
    e1 = transcript.add_silence(2)
    transcript.add_annotation(
        AnnotationType.ASIDE_REQUEST,
        "benjamin",
        frozenset({"benjamin", "alice"}),
    )
    e2 = transcript.add_locution("alice", "D'accord.")
    e3 = transcript.add_event(
        EventType.ASIDE_START,
        payload={"participants": ["alice", "benjamin"]},
    )
    e4 = transcript.add_event(
        EventType.ASIDE_ADD_PARTICIPANT,
        payload={"participant": "charlie"},
    )
    e5 = transcript.add_event(
        EventType.ASIDE_REMOVE_PARTICIPANT,
        payload={"participant": "charlie"},
    )
    e6 = transcript.add_event(EventType.ASIDE_END)
    assert e0.state == INITIAL_STATE
    assert e1.state == GameState(hands_raised=frozenset({"david"}))
    assert e2.state == GameState(
        hands_raised=frozenset({"david"}), aside_requests=frozenset({"benjamin"})
    )
    assert e3.state == e2.state
    assert e4.state == GameState(
        hands_raised=frozenset({"david"}),
        aside_requests=frozenset({"benjamin"}),
        aside=frozenset({"alice", "benjamin"}),
    )
    assert e5.state == GameState(
        hands_raised=frozenset({"david"}),
        aside_requests=frozenset({"benjamin"}),
        aside=frozenset({"alice", "benjamin", "charlie"}),
    )
    assert e6.state == e4.state


def test_ongoing_aside_keeps_pending_requests():
    # conception 2.6 : le déclenchement de l'aparté ne consomme pas la demande en
    # attente — seule l'annulation la lève ; la consommation par le
    # déclenchement est un point du moteur (phase 2).
    transcript = make_transcript()
    transcript.add_silence(1)
    transcript.add_annotation(
        AnnotationType.ASIDE_REQUEST, "benjamin", frozenset({"benjamin", "alice"})
    )
    transcript.add_event(
        EventType.ASIDE_START, payload={"participants": ["alice", "benjamin"]}
    )
    assert transcript.state.aside == frozenset({"alice", "benjamin"})
    assert transcript.state.aside_requests == frozenset({"benjamin"})


def test_transcript_state_is_current_tail_state():
    # conception 2.6 : transcript.state est l'état après le dernier événement et ses
    # annotations — l'état auquel la prochaine action s'exerce.
    transcript = make_transcript()
    assert transcript.state == INITIAL_STATE
    transcript.add_locution("charlie", "Bonsoir.")
    transcript.add_annotation(
        AnnotationType.HAND_RAISE, "david", transcript.all_participant_ids
    )
    assert transcript.state == GameState(hands_raised=frozenset({"david"}))
    transcript.add_annotation(
        AnnotationType.HAND_LOWER, "david", transcript.all_participant_ids
    )
    assert transcript.state == INITIAL_STATE


def test_transcript_state_updates_on_event_effects():
    # conception 2.6 : l'effet propre d'un événement d'aparté entre dans l'état
    # courant dès l'insertion.
    transcript = make_transcript()
    transcript.add_silence(1)
    transcript.add_event(
        EventType.ASIDE_START, payload={"participants": ["alice", "benjamin"]}
    )
    assert transcript.state.aside == frozenset({"alice", "benjamin"})
    transcript.add_event(EventType.ASIDE_END)
    assert transcript.state.aside == frozenset()


def test_hand_raise_rejects_already_raised():
    # I.7, conception 2.6 : jamais lever une main déjà levée.
    transcript = make_transcript()
    transcript.add_locution("charlie", "Bonsoir.")
    transcript.add_annotation(
        AnnotationType.HAND_RAISE, "david", transcript.all_participant_ids
    )
    with pytest.raises(ValueError):
        transcript.add_annotation(
            AnnotationType.HAND_RAISE, "david", transcript.all_participant_ids
        )


def test_hand_lower_requires_raised_hand():
    # I.7, conception 2.6 : jamais baisser une main baissée.
    transcript = make_transcript()
    transcript.add_locution("charlie", "Bonsoir.")
    with pytest.raises(ValueError):
        transcript.add_annotation(
            AnnotationType.HAND_LOWER, "david", transcript.all_participant_ids
        )
    transcript.add_annotation(
        AnnotationType.HAND_RAISE, "david", transcript.all_participant_ids
    )
    transcript.add_annotation(
        AnnotationType.HAND_LOWER, "david", transcript.all_participant_ids
    )
    assert transcript.state == INITIAL_STATE


def test_parallel_hand_raises_are_allowed():
    # conception 2.5 : deux mains levées simultanées (auteurs distincts) sont
    # légitimes.
    transcript = make_transcript()
    transcript.add_locution("charlie", "Bonsoir.")
    transcript.add_annotation(
        AnnotationType.HAND_RAISE, "david", transcript.all_participant_ids
    )
    transcript.add_annotation(
        AnnotationType.HAND_RAISE, "benjamin", transcript.all_participant_ids
    )
    assert transcript.state.hands_raised == frozenset({"david", "benjamin"})


def test_aside_request_rejects_game_master():
    # I.7, conception 2.6 : la demande d'aparté est réservée aux joueurs.
    transcript = make_transcript()
    transcript.add_silence(1)
    with pytest.raises(ValueError):
        transcript.add_annotation(
            AnnotationType.ASIDE_REQUEST, "alice", frozenset({"alice"})
        )


def test_aside_request_rejects_duplicate_pending():
    # I.7, conception 2.6 : une seule demande en attente par participant — les
    # demandes distinctes (autres joueurs) restent permises.
    transcript = make_transcript()
    transcript.add_silence(1)
    transcript.add_annotation(
        AnnotationType.ASIDE_REQUEST, "benjamin", frozenset({"benjamin", "alice"})
    )
    with pytest.raises(ValueError):
        transcript.add_annotation(
            AnnotationType.ASIDE_REQUEST, "benjamin", frozenset({"benjamin", "alice"})
        )
    transcript.add_annotation(
        AnnotationType.ASIDE_REQUEST, "charlie", frozenset({"charlie", "alice"})
    )
    assert transcript.state.aside_requests == frozenset({"benjamin", "charlie"})


def test_aside_request_cancel_requires_pending():
    # I.7, conception 2.6 : l'annulation suppose une demande en attente.
    transcript = make_transcript()
    transcript.add_silence(1)
    with pytest.raises(ValueError):
        transcript.add_annotation(
            AnnotationType.ASIDE_REQUEST_CANCEL,
            "benjamin",
            frozenset({"benjamin", "alice"}),
        )


def test_aside_request_cancel_then_new_request():
    transcript = make_transcript()
    transcript.add_silence(1)
    transcript.add_annotation(
        AnnotationType.ASIDE_REQUEST, "benjamin", frozenset({"benjamin", "alice"})
    )
    transcript.add_annotation(
        AnnotationType.ASIDE_REQUEST_CANCEL,
        "benjamin",
        frozenset({"benjamin", "alice"}),
    )
    assert transcript.state.aside_requests == frozenset()
    transcript.add_annotation(
        AnnotationType.ASIDE_REQUEST, "benjamin", frozenset({"benjamin", "alice"})
    )
    assert transcript.state.aside_requests == frozenset({"benjamin"})


def test_aside_start_requires_valid_participants_payload():
    # I.8, conception 2.6 : payload participants présent, non vide, sans doublon,
    # connu et incluant le MJ.
    transcript = make_transcript()
    transcript.add_silence(1)
    for payload in (None, {}, {"participants": []}):
        with pytest.raises(ValueError):
            transcript.add_event(EventType.ASIDE_START, payload=payload)
    with pytest.raises(ValueError):
        transcript.add_event(EventType.ASIDE_START, payload={"participants": ["nobody"]})
    with pytest.raises(ValueError):
        transcript.add_event(
            EventType.ASIDE_START,
            payload={"participants": ["alice", "benjamin", "benjamin"]},
        )
    with pytest.raises(ValueError):
        transcript.add_event(
            EventType.ASIDE_START, payload={"participants": ["benjamin", "charlie"]}
        )
    transcript.add_event(
        EventType.ASIDE_START, payload={"participants": ["alice", "benjamin"]}
    )
    assert transcript.state.aside == frozenset({"alice", "benjamin"})


def test_aside_start_rejects_ongoing_aside():
    # I.8, conception 2.6 : les apartés ne s'imbriquent pas.
    transcript = make_transcript()
    transcript.add_silence(1)
    transcript.add_event(
        EventType.ASIDE_START, payload={"participants": ["alice", "benjamin"]}
    )
    with pytest.raises(ValueError):
        transcript.add_event(
            EventType.ASIDE_START, payload={"participants": ["alice", "charlie"]}
        )
    transcript.add_event(EventType.ASIDE_END)
    transcript.add_event(
        EventType.ASIDE_START, payload={"participants": ["alice", "charlie"]}
    )
    assert transcript.state.aside == frozenset({"alice", "charlie"})


def test_aside_end_requires_ongoing_aside():
    transcript = make_transcript()
    transcript.add_silence(1)
    with pytest.raises(ValueError):
        transcript.add_event(EventType.ASIDE_END)


def test_aside_add_requires_ongoing_aside_and_valid_participant():
    transcript = make_transcript()
    transcript.add_silence(1)
    with pytest.raises(ValueError):
        transcript.add_event(
            EventType.ASIDE_ADD_PARTICIPANT, payload={"participant": "charlie"}
        )
    with pytest.raises(ValueError):
        transcript.add_event(EventType.ASIDE_ADD_PARTICIPANT)
    transcript.add_event(
        EventType.ASIDE_START, payload={"participants": ["alice", "benjamin"]}
    )
    with pytest.raises(ValueError):
        transcript.add_event(EventType.ASIDE_ADD_PARTICIPANT, payload={"participant": "nobody"})
    with pytest.raises(ValueError):
        transcript.add_event(EventType.ASIDE_ADD_PARTICIPANT, payload={"participant": "benjamin"})
    transcript.add_event(
        EventType.ASIDE_ADD_PARTICIPANT, payload={"participant": "charlie"}
    )
    assert transcript.state.aside == frozenset({"alice", "benjamin", "charlie"})


def test_aside_remove_requires_member_and_not_game_master():
    # I.8, conception 2.6 : le retrait suppose un membre de l'aparté — et le MJ ne
    # peut pas se retirer de l'aparté qu'il pilote.
    transcript = make_transcript()
    transcript.add_silence(1)
    transcript.add_event(
        EventType.ASIDE_START, payload={"participants": ["alice", "benjamin", "charlie"]}
    )
    with pytest.raises(ValueError):
        transcript.add_event(
            EventType.ASIDE_REMOVE_PARTICIPANT, payload={"participant": "nobody"}
        )
    with pytest.raises(ValueError):
        transcript.add_event(
            EventType.ASIDE_REMOVE_PARTICIPANT, payload={"participant": "alice"}
        )
    transcript.add_event(
        EventType.ASIDE_REMOVE_PARTICIPANT, payload={"participant": "charlie"}
    )
    with pytest.raises(ValueError):
        transcript.add_event(
            EventType.ASIDE_REMOVE_PARTICIPANT, payload={"participant": "charlie"}
        )
    assert transcript.state.aside == frozenset({"alice", "benjamin"})


def test_document_grant_rejects_invalid_participants():
    # I.9, conception 2.6 : destinataires présents, non vides et connus.
    transcript = make_transcript()
    transcript.add_document(Document(id="lettre", content="Une lettre."))
    transcript.add_silence(1)
    for payload in (
        None,
        {"document_id": "lettre"},
        {"document_id": "lettre", "participants": []},
        {"document_id": "lettre", "participants": ["nobody"]},
    ):
        with pytest.raises(ValueError):
            transcript.add_annotation(
                AnnotationType.DOCUMENT_GRANT,
                "alice",
                transcript.all_participant_ids,
                payload=payload,
            )
    transcript.add_annotation(
        AnnotationType.DOCUMENT_GRANT,
        "alice",
        transcript.all_participant_ids,
        payload={"document_id": "lettre", "participants": ["benjamin"]},
    )
    assert transcript.state.documents == frozenset({("lettre", "benjamin")})


def test_document_grant_rejects_duplicate():
    # I.9, conception 2.6 : pas d'octroi en double.
    transcript = make_transcript()
    transcript.add_document(Document(id="lettre", content="Une lettre."))
    transcript.add_silence(1)
    transcript.add_annotation(
        AnnotationType.DOCUMENT_GRANT,
        "alice",
        transcript.all_participant_ids,
        payload={"document_id": "lettre", "participants": ["benjamin", "charlie"]},
    )
    with pytest.raises(ValueError):
        transcript.add_annotation(
            AnnotationType.DOCUMENT_GRANT,
            "alice",
            transcript.all_participant_ids,
            payload={"document_id": "lettre", "participants": ["charlie"]},
        )
    assert transcript.state.documents == frozenset(
        {("lettre", "benjamin"), ("lettre", "charlie")}
    )


def test_document_revoke_requires_access():
    # I.9, conception 2.6 : pas de révocation sans accès, pas de double révocation.
    transcript = make_transcript()
    transcript.add_document(Document(id="lettre", content="Une lettre."))
    transcript.add_silence(1)
    with pytest.raises(ValueError):
        transcript.add_annotation(
            AnnotationType.DOCUMENT_REVOKE,
            "alice",
            transcript.all_participant_ids,
            payload={"document_id": "lettre", "participants": ["benjamin"]},
        )
    transcript.add_annotation(
        AnnotationType.DOCUMENT_GRANT,
        "alice",
        transcript.all_participant_ids,
        payload={"document_id": "lettre", "participants": ["benjamin", "charlie"]},
    )
    transcript.add_annotation(
        AnnotationType.DOCUMENT_REVOKE,
        "alice",
        transcript.all_participant_ids,
        payload={"document_id": "lettre", "participants": ["benjamin"]},
    )
    assert transcript.state.documents == frozenset({("lettre", "charlie")})
    with pytest.raises(ValueError):
        transcript.add_annotation(
            AnnotationType.DOCUMENT_REVOKE,
            "alice",
            transcript.all_participant_ids,
            payload={"document_id": "lettre", "participants": ["benjamin"]},
        )


def test_delete_after_rolls_back_annotation_effect():
    # conception 2.6 : une annotation jetée par la coupure perd son effet — la main
    # redevient levable.
    transcript = make_transcript()
    transcript.add_locution("charlie", "J'aime les chatons")
    transcript.add_annotation(
        AnnotationType.HAND_RAISE, "david", transcript.all_participant_ids
    )
    assert transcript.state.hands_raised == frozenset({"david"})
    transcript.delete_after(Marker(event_index=0, boundary=1))
    assert transcript.state == INITIAL_STATE
    transcript.add_annotation(
        AnnotationType.HAND_RAISE, "david", transcript.all_participant_ids
    )
    assert transcript.state.hands_raised == frozenset({"david"})


def test_delete_after_rolls_back_ongoing_aside():
    # conception 2.6 : une coupure supprimant l'aparté vide l'état d'aparté — un
    # nouvel aparté est re-déclenchable ; le snapshot du préfixe gardé est
    # invariable.
    transcript = make_transcript()
    first = transcript.add_locution("charlie", "Bonsoir.")
    transcript.add_event(
        EventType.ASIDE_START, payload={"participants": ["alice", "benjamin"]}
    )
    assert transcript.state.aside == frozenset({"alice", "benjamin"})
    snapshot = transcript.event(0).state
    transcript.delete_after(Marker(event_index=0, boundary=1))
    assert transcript.state == INITIAL_STATE
    assert transcript.event(0) is first
    assert transcript.event(0).state == snapshot
    transcript.add_event(
        EventType.ASIDE_START, payload={"participants": ["alice", "charlie"]}
    )
    assert transcript.state.aside == frozenset({"alice", "charlie"})


def test_delete_after_all_restores_initial_state():
    transcript = make_transcript()
    transcript.add_silence(2)
    transcript.add_annotation(
        AnnotationType.HAND_RAISE, "david", transcript.all_participant_ids
    )
    transcript.delete_after(Marker(event_index=-1, boundary=0))
    assert len(transcript) == 0
    assert transcript.state == INITIAL_STATE
    transcript.add_silence(1)
    transcript.add_annotation(
        AnnotationType.HAND_RAISE, "david", transcript.all_participant_ids
    )
    assert transcript.state.hands_raised == frozenset({"david"})


def test_state_is_world_state_regardless_of_visibility():
    # conception 2.6 : l'état est l'état du monde (omniscient) — la visibilité des
    # actions est filtrée à la consommation (présentation, prompt), pas
    # dans l'état stocké.
    transcript = make_transcript()
    transcript.add_silence(2)
    transcript.add_annotation(
        AnnotationType.HAND_RAISE, "david", frozenset({"david", "alice"})
    )
    transcript.add_annotation(
        AnnotationType.ASIDE_REQUEST, "benjamin", frozenset({"benjamin", "alice"})
    )
    assert transcript.state.hands_raised == frozenset({"david"})
    assert transcript.state.aside_requests == frozenset({"benjamin"})


def test_projects_to_visible_events_only():
    # conception 3, 2.7 : le filtrage est un point du moteur (pas de la réplique) —
    # la réplique ne porte que l'événement visible, le moteur réserve un
    # slot vide (`skip_event`) sinon.
    transcript = make_transcript()
    event = transcript.add_locution(
        "charlie", "Bonjour.", visibility=frozenset({"charlie", "alice"})
    )
    assert transcript.projects_to(event, "charlie")
    assert transcript.projects_to(event, "alice")
    assert not transcript.projects_to(event, "benjamin")
    assert not transcript.projects_to(event, "david")


def test_aside_add_and_end_carry_the_world_hands():
    # spec I.8, conception 2.6 : l'ajout d'un participant et la fin de
    # l'aparté portent l'état des mains du monde, pour les copies qui ont
    # manqué des changements de main ; l'état du monde est inchangé.
    transcript = make_transcript()
    transcript.add_locution("alice", "Avant.")
    transcript.add_annotation(
        AnnotationType.HAND_RAISE, "david", transcript.all_participant_ids
    )
    transcript.add_event(
        EventType.ASIDE_START, payload={"participants": ["alice", "benjamin"]}
    )
    members = frozenset({"alice", "benjamin"})
    transcript.add_locution("alice", "Pendant.", visibility=members)
    transcript.add_annotation(AnnotationType.HAND_RAISE, "benjamin", members)
    add = transcript.add_event(
        EventType.ASIDE_ADD_PARTICIPANT, payload={"participant": "charlie"}
    )
    assert add.payload["hands_raised"] == ["benjamin", "david"]
    end = transcript.add_event(EventType.ASIDE_END)
    assert end.payload["hands_raised"] == ["benjamin", "david"]
    assert transcript.state.hands_raised == frozenset({"benjamin", "david"})
    assert transcript.state.aside == frozenset()


def test_state_at_marker_is_the_prefix_state():
    # conception 2.6 : l'état du monde au marqueur — l'état du préfixe jusqu'au
    # marqueur : les événements complets avant le marqueur (effet de
    # l'événement + annotations, à l'ordre des ticks) et les annotations
    # des ticks strictement antérieurs au marqueur sur l'événement qui le
    # contient. La base de la pré-validation du moteur (conception 2.6).
    transcript = make_transcript()
    assert transcript.state_at(Marker(event_index=-1, boundary=0)) is INITIAL_STATE

    # Une locution n'a pas d'effet propre : l'état à n'importe lequel de
    # ses ticks est l'état initial.
    locution = transcript.add_locution("alice", "Bonjour ! Comment allez-vous ?")
    duration = locution.duration_ticks
    assert transcript.state_at(Marker(event_index=0, boundary=1)) is INITIAL_STATE
    assert transcript.state_at(Marker(event_index=0, boundary=duration - 2)) is INITIAL_STATE

    # La main levée en fin de locution (dernier tick) : absente de l'état
    # avant son tick, présente dans l'état de queue.
    transcript.add_annotation(
        AnnotationType.HAND_RAISE, "charlie", transcript.all_participant_ids
    )
    assert transcript.state_at(Marker(event_index=0, boundary=duration - 1)) is INITIAL_STATE
    tail = transcript.state_at(Marker(event_index=0, boundary=duration))
    assert tail.hands_raised == frozenset({"charlie"})

    # L'effet de l'événement d'aparté n'est appliqué qu'à sa fin : l'état
    # au début de l'événement (la queue de l'événement précédent) ne
    # l'inclut pas.
    transcript.add_event(
        EventType.ASIDE_START, payload={"participants": ["alice", "benjamin"]}
    )
    before = transcript.state_at(Marker(event_index=1, boundary=0))
    assert before.aside == frozenset()
    assert before.hands_raised == frozenset({"charlie"})
    after = transcript.state_at(Marker(event_index=1, boundary=1))
    assert after.aside == frozenset({"alice", "benjamin"})
    assert after.hands_raised == frozenset({"charlie"})


def test_state_at_rejects_malformed_negative_markers():
    # Fail-fast : `INITIAL_STATE` n'est renvoyé que pour le marqueur de
    # départ `(-1, 0)` — un marqueur négatif mal formé est refusé comme
    # tout autre marqueur hors du transcript (convention ValueError du
    # module).
    transcript = make_transcript()
    assert transcript.state_at(Marker(event_index=-1, boundary=0)) is INITIAL_STATE
    for marker in (
        Marker(event_index=-1, boundary=5),
        Marker(event_index=-7, boundary=0),
        Marker(event_index=-2, boundary=1),
    ):
        with pytest.raises(ValueError):
            transcript.state_at(marker)


def test_state_at_rejects_markers_beyond_the_tail():
    # Le domaine de marqueur est celui du reste de l'API (`commit_to`,
    # `delete_after`, conception 2.1) : l'index dans `[-1, len)` — le marqueur
    # pointe dans le contenu ; `Marker(len, ·)` pointe sur un événement
    # qui n'existe pas et est refusé (la fin du contenu s'exprime sur la
    # face arrière `(i, durée)` ; l'« état après tout » est la propriété
    # `state`).
    transcript = make_transcript()
    transcript.add_locution("alice", "Bonjour ! Comment allez-vous ?")
    length = len(transcript)
    for marker in (
        Marker(event_index=length, boundary=0),
        Marker(event_index=length, boundary=1),
        Marker(event_index=length + 1, boundary=0),
    ):
        with pytest.raises(ValueError):
            transcript.state_at(marker)
    # Le départ et la face arrière de la fin du contenu restent des
    # marqueurs légitimes : l'état après tout est celui du cœur.
    assert transcript.state_at(Marker(event_index=0, boundary=0)) is INITIAL_STATE
    duration = transcript.event(0).duration_ticks
    assert transcript.state_at(Marker(event_index=0, boundary=duration)) is INITIAL_STATE


def test_extend_locution_canonical_restores_a_tail_as_is():
    # conception 4.4 : la fin d'un texte humain, déjà canonique, est remise
    # telle quelle après une insertion — sans re-normalisation.
    transcript = make_transcript()
    locution = transcript.add_locution("alice", "Bonjour, comment allez-vous ?")
    text, cuts = locution.text, locution.cuts
    base = cuts[2]
    tail = (text[base:], tuple(c - base for c in cuts[3:]))
    transcript.delete_after(Marker(event_index=0, boundary=3))
    transcript.add_annotation(
        AnnotationType.HAND_RAISE, "charlie", transcript.all_participant_ids
    )
    transcript.extend_locution_canonical(*tail)
    event = transcript.event(0)
    assert (event.text, event.cuts) == (text, cuts)
    assert list(event.annotations) == [2]


def test_present_at_a_junction_is_named_at_the_start_of_the_next_event():
    # conception 2.7 : (0, 3) et (1, 0) sont le même instant ; le présent
    # prend le second nom dès que l'événement suivant existe
    transcript = make_transcript()
    transcript.add_locution("charlie", "Bonjour.")  # 3 ticks
    assert transcript.present == Marker(event_index=0, boundary=0)
    transcript.commit_to(Marker(event_index=0, boundary=3))
    assert transcript.present == Marker(event_index=0, boundary=3)
    transcript.add_silence(5)
    assert transcript.present == Marker(event_index=1, boundary=0)
    # l'autre nom de l'instant reste utilisable : rien n'est commité après
    transcript.commit_to(Marker(event_index=0, boundary=3))
    transcript.delete_after(Marker(event_index=0, boundary=3))
    assert transcript.present == Marker(event_index=0, boundary=3)
    transcript.add_silence(5)
    transcript.commit_to(Marker(event_index=1, boundary=2))
    with pytest.raises(ValueError):
        transcript.delete_after(Marker(event_index=0, boundary=3))


def test_remove_annotation_pops_it_from_the_last_frontier():
    # spec II.1 : un geste annulé avant d'être entendu ne laisse pas de trace
    transcript = make_transcript()
    everyone = transcript.all_participant_ids
    transcript.add_silence(3)
    transcript.add_annotation(AnnotationType.HAND_RAISE, "charlie", everyone)
    transcript.add_annotation(AnnotationType.HAND_RAISE, "david", everyone)
    removed = transcript.remove_annotation(AnnotationType.HAND_RAISE, "charlie")
    assert removed.author == "charlie"
    assert [a.author for a in transcript.event(0).annotations[2]] == ["david"]
    assert transcript.state.hands_raised == {"david"}
    transcript.remove_annotation(AnnotationType.HAND_RAISE, "david")
    assert transcript.event(0).annotations == {}
    assert transcript.state.hands_raised == frozenset()
    with pytest.raises(ValueError):
        transcript.remove_annotation(AnnotationType.HAND_RAISE, "david")


def test_remove_annotation_never_touches_what_has_been_heard():
    transcript = make_transcript()
    transcript.add_silence(3)
    transcript.add_annotation(
        AnnotationType.HAND_RAISE, "charlie", transcript.all_participant_ids
    )
    transcript.commit_to(Marker(event_index=0, boundary=3))
    with pytest.raises(ValueError):
        transcript.remove_annotation(AnnotationType.HAND_RAISE, "charlie")
