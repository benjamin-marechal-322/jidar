import pytest

from jidar.transcript.cut_points import cut_points
from jidar.transcript.model import (
    Annotation,
    AnnotationType,
    Document,
    EventType,
    Marker,
    Participant,
    ParticipantRole,
    Transcript,
    event_prefix,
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
    # le tick d'ouverture, vide, puis les ticks du texte (spec I.3)
    assert event.ticks == ["", "J", "'aime", " l", "es", " ch", "at", "ons"]
    assert event.cuts == (0, 1, 6, 8, 10, 13, 15, 18)  # bornes des ticks (conception 2.1)
    assert event.duration_ticks == 8  # ouverture comprise (conception 2.1)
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
    silence = transcript.add_silence(40)
    assert silence.duration_ticks == 41  # le tick d'ouverture et 40 ticks (conception 2.1)
    transcript.extend_silence(9)
    assert silence.duration_ticks == 50


def test_extend_silence_validation():
    transcript = make_transcript()
    transcript.add_silence(4)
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


def test_a_silence_may_last_zero_seconds():
    # spec I.5 : un silence réduit à son tick d'ouverture dure 0 s ; un
    # nombre de ticks négatif est refusé.
    transcript = make_transcript()
    with pytest.raises(ValueError):
        transcript.add_silence(-5)
    assert transcript.add_silence(0).duration_ticks == 1


def test_add_event_rejects_silence():
    # conception 2.1 : les silences passent par add_silence (durée initiale), comme
    # les locutions par add_locution.
    transcript = make_transcript()
    with pytest.raises(ValueError):
        transcript.add_event(EventType.SILENCE)


def test_add_locution_rejects_unknown_speaker():
    transcript = make_transcript()
    with pytest.raises(ValueError):
        transcript.add_locution("inconnu", "Bonsoir.")
    assert len(transcript) == 0


def test_add_locution_rejects_empty_text():
    # une locution s'ouvre sans texte (spec I.4) ; un texte donné doit être
    # non vide, et n'ouvre rien s'il est refusé.
    transcript = make_transcript()
    with pytest.raises(ValueError):
        transcript.add_locution("charlie", "")
    assert len(transcript) == 0
    event = transcript.add_locution("charlie")
    assert (event.text, event.cuts, event.duration_ticks) == ("", (0,), 1)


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
    transcript.add_silence(9)
    annotation = transcript.add_annotation(
        AnnotationType.HAND_RAISE,
        "denis",
        frozenset({"denis", "alice"}),
    )
    assert transcript.event(0).annotations == {9: [annotation]}  # dernier tick dérivé (durée 10)


def test_annotation_on_silence_stays_at_insertion_tick():
    # la position est dérivée du dernier tick au moment de l'insertion :
    # elle reste au tick d'insertion quand la durée continue de croître
    # (conception 2.5) ; un silence a une durée strictement positive dès sa
    # création (conception 2.1), il porte donc toujours un dernier tick.
    transcript = make_transcript()
    transcript.add_silence(0)
    annotation = transcript.add_annotation(
        AnnotationType.HAND_RAISE,
        "denis",
        frozenset({"denis", "alice"}),
    )
    assert transcript.event(0).annotations == {0: [annotation]}
    transcript.extend_silence(99)
    assert transcript.event(0).annotations == {0: [annotation]}
    assert transcript.event(0).duration_ticks == 100


def test_annotations_can_share_a_position():
    # deux actions concurrentes sur le même tick : le module n'impose aucune
    # borne au nombre d'annotations par position — l'arbitrage des actions
    # concurrentes est un point du moteur (conception 2.5, 4.4).
    transcript = make_transcript()
    transcript.add_locution("charlie", "Un long discours.")
    last_tick = len(transcript.event(0).ticks) - 1
    first = transcript.add_annotation(
        AnnotationType.HAND_RAISE,
        "denis",
        frozenset({"denis", "alice"}),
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
            frozenset({"benjamin", "denis"}),  # denis ne perçoit pas l'événement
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


def test_annotation_author_must_be_known():
    transcript = make_transcript()
    transcript.add_silence(2)
    with pytest.raises(ValueError):
        transcript.add_annotation(
            AnnotationType.HAND_RAISE, "inconnu", transcript.all_participant_ids | {"inconnu"}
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
        payload={"document_id": "lettre", "participants": ["charlie", "denis"]},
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


def test_document_identifier_is_unique():
    # un document enregistré n'est pas remplacé en silence : des octrois
    # peuvent déjà le référencer.
    transcript = make_transcript()
    transcript.add_document(Document(id="lettre", content="Version 1"))
    with pytest.raises(ValueError):
        transcript.add_document(Document(id="lettre", content="Version 2"))
    assert transcript.document("lettre").content == "Version 1"


def test_annotations_never_carry_annotations():
    # structurelle : une Annotation ne porte ni son rattachement ni sa
    # position — la position est la clé de la map de l'événement (conception 2.5).
    fields = Annotation.__dataclass_fields__
    assert "annotations" not in fields
    assert "position" not in fields


def test_absolute_tick_is_stored_prefix_sum():
    # conception 2.1 : start_tick est stocké à l'insertion en O(1), et reste égal à la
    # somme préfixe des durées des événements précédents.
    transcript = make_transcript()
    first = transcript.add_locution("charlie", "J'aime les chatons")  # 8 ticks
    transcript.add_silence(9)  # 10 ticks
    transcript.add_locution("denis", "Ok.")  # 2 ticks
    transcript.add_silence(4)
    assert transcript.absolute_tick(0) == 0
    assert transcript.absolute_tick(1) == len(first.ticks)
    assert transcript.absolute_tick(2) == len(first.ticks) + 10
    assert transcript.absolute_tick(3) == len(first.ticks) + 10 + 2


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
    silence = transcript.add_silence(9)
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
    second = transcript.add_locution("denis", "Ok.")  # 1 tick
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


def test_extend_locution_recomputes_text_and_cuts():
    transcript = make_transcript()
    locution = transcript.add_locution("charlie", "J'aime")
    transcript.extend_locution(" les chatons")
    assert locution.text == "J'aime les chatons"
    assert locution.ticks == ["", "J", "'aime", " l", "es", " ch", "at", "ons"]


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
    duration_before = locution.duration_ticks
    transcript.extend_locution(" super")
    assert locution.duration_ticks > duration_before
    transcript.add_silence(5)
    assert transcript.absolute_tick(1) == len(locution.ticks)
    assert transcript.absolute_tick(1) > duration_before


def test_extend_locution_rejects_chunk_without_leading_space():
    # contrat de frontière de mot (conception 2.3) : un morceau commence par
    # une espace — une locution est produite par morceaux coupés entre deux
    # mots.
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
    # de numéro coupé (contrat de frontière de mot, conception 2.3) : la conversion a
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
    transcript.delete_after(Marker(event_index=0, boundary=2))
    assert transcript.event(0).text == "aime"
    assert transcript.event(0).cuts == (0, 4)  # la coupure finale ferme « aime » (conception 2.1)
    transcript.extend_locution(" fin")
    assert transcript.event(0).text == "aime fin"
    assert transcript.event(0).cuts == (0, 4, 6, 8)
    assert transcript.event(0).cuts == (
        0,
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
    assert transcript.event(0).cuts == (0, 1, 4, 8, 10)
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
    assert transcript.event(0).cuts == (0, 1, 4, 7, 9)
    assert transcript.event(0).ticks == ["", "B", "onj", "our", " !"]
    single = make_transcript().add_locution("charlie", "Bonjour !")
    assert single.cuts == transcript.event(0).cuts
    assert single.ticks == transcript.event(0).ticks


def test_non_breaking_space_glues_in_locution():
    # conception 2.3 : le participant qui veut souder écrit l'insécable — « Bonjour ! »
    # d'un seul tenant, aucun tick isolé.
    event = make_transcript().add_locution("charlie", "Bonjour\u00a0!")
    assert event.cuts == (0, 1, 4, 9)
    assert event.ticks == ["", "B", "onj", "our\u00a0!"]


def test_annotation_position_closes_tick_at_its_boundary():
    # conception 2.1 : l'annotation qui ferme le tick k est posée à sa borne droite
    # cuts[k] — pour le dernier tick d'une locution, c'est la fin du texte
    # (`cuts[-1] == len(text)`) ; l'extension ne déplace pas la borne.
    transcript = make_transcript()
    locution = transcript.add_locution("charlie", "J'aime")
    last_tick = len(locution.ticks) - 1
    annotation = transcript.add_annotation(
        AnnotationType.HAND_RAISE,
        "denis",
        frozenset({"denis", "alice"}),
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
            "denis",
            frozenset({"denis", "alice"}),
        )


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


def test_event_prefix_is_a_copy_even_when_nothing_is_cut():
    transcript = make_transcript()
    event = transcript.add_silence(2)
    transcript.add_annotation(
        AnnotationType.HAND_RAISE, "charlie", transcript.all_participant_ids
    )
    whole = event_prefix(event, 3)
    assert whole == event
    assert whole is not event
    assert whole.annotations is not event.annotations
    shorter = event_prefix(event, 2)
    assert (shorter.duration_ticks, shorter.annotations) == (2, {})
    assert (event.duration_ticks, list(event.annotations)) == (3, [2])


def test_event_prefix_rejects_an_empty_prefix():
    # une durée est strictement positive (conception 2.1) ; un événement
    # d'aparté, instantané, n'a pas de préfixe plus court que lui.
    transcript = make_transcript()
    silence = transcript.add_silence(3)
    aside = transcript.add_event(EventType.ASIDE_START, payload={"participants": ["alice"]})
    for event in (silence, aside):
        with pytest.raises(ValueError):
            event_prefix(event, 0)
    assert event_prefix(aside, 1) == aside


def test_remove_annotation_pops_it_from_the_last_frontier():
    # spec II.1 : un geste annulé avant d'être entendu ne laisse pas de trace
    transcript = make_transcript()
    everyone = transcript.all_participant_ids
    transcript.add_silence(2)
    transcript.add_annotation(AnnotationType.HAND_RAISE, "charlie", everyone)
    transcript.add_annotation(AnnotationType.HAND_RAISE, "denis", everyone)
    removed = transcript.remove_annotation(AnnotationType.HAND_RAISE, "charlie")
    assert removed.author == "charlie"
    assert [a.author for a in transcript.event(0).annotations[2]] == ["denis"]
    assert transcript.state.hands_raised == {"denis"}
    transcript.remove_annotation(AnnotationType.HAND_RAISE, "denis")
    assert transcript.event(0).annotations == {}
    assert transcript.state.hands_raised == frozenset()
    with pytest.raises(ValueError):
        transcript.remove_annotation(AnnotationType.HAND_RAISE, "denis")


def test_remove_annotation_never_touches_what_has_been_heard():
    transcript = make_transcript()
    transcript.add_silence(2)
    transcript.add_annotation(
        AnnotationType.HAND_RAISE, "charlie", transcript.all_participant_ids
    )
    transcript.commit_to(Marker(event_index=0, boundary=3))
    with pytest.raises(ValueError):
        transcript.remove_annotation(AnnotationType.HAND_RAISE, "charlie")
