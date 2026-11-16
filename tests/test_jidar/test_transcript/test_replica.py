"""La réplique d'un participant : une instance dense du cœur (conception 2.7).

La réplique est mise à jour par les opérations du cœur : le moteur filtre
avant d'appeler les participants (événement porté → opération d'ajout,
événement non porté → `skip_event`), et la troncature du transcript
moteur s'applique à la réplique telle quelle au marqueur du transcript
(III.2). La réplique ne porte ni présent, ni identification de
participant, ni logique de visibilité : elle est totalement rendable.
Elle porte l'état de son contenu — l'état perçu par le participant (conception 2.6).
Aucun test du filtrage ici — le filtrage est un point du moteur (conception 2.7).
"""

import pytest

from jidar.participant.operation import ReplicaOperation, ReplicaOperationKind, apply_to_core
from jidar.transcript.model import (
    INITIAL_STATE,
    AnnotationType,
    EndCause,
    EventType,
    Marker,
    Transcript,
)
from test_jidar.test_transcript.helpers import (
    extension_content,
    locution_content,
    make_replica,
    make_transcript,
)


def test_replica_is_dense_and_aligned_with_transcript_indices():
    # densité : un slot par événement du transcript, la position est
    # l'index du transcript — slot SKIP pour l'événement non porté (conception 2.7).
    transcript = make_transcript()
    replica = make_replica()
    transcript.add_locution("charlie", "Bonjour.")  # ev0 : porté
    replica.add_locution("charlie", *locution_content("Bonjour."))
    transcript.add_locution(
        "charlie", "Un secret.", visibility=frozenset({"charlie", "alice"})
    )  # ev1 : non porté par la réplique
    replica.skip_event()
    transcript.add_locution("david", "Et vous ?")  # ev2 : porté
    replica.add_locution("david", *locution_content("Et vous ?"))
    assert [e.type is not EventType.SKIP for e in replica.events] == [
        True,
        False,
        True,
    ]
    assert len(replica) == 3
    # l'alignement des index : la réplique porte l'événement 2 du
    # transcript au slot 2, avec le même contenu.
    assert replica.event(2).speaker == transcript.event(2).speaker
    assert replica.event(2).text == transcript.event(2).text


def test_replica_holds_local_copies():
    # autonomie : les événements de la réplique sont des objets
    # indépendants — le moteur transmet les opérations, pas les objets
    # (conception 2.7) ; ni l'extension ni l'annotation du transcript ne se
    # propagent.
    transcript = make_transcript()
    replica = make_replica()
    transcript.add_locution("charlie", "J'aime")
    replica.add_locution("charlie", *locution_content("J'aime"))
    assert replica.event(0) is not transcript.event(0)
    transcript.extend_locution(" les chatons")
    assert replica.event(0).text == "J'aime"
    replica.extend_locution(*extension_content(" les chatons", "J'aime"))
    assert replica.event(0).text == "J'aime les chatons"
    transcript.add_annotation(
        AnnotationType.HAND_RAISE, "david", transcript.all_participant_ids
    )
    assert replica.event(0).annotations == {}
    replica.add_annotation(
        AnnotationType.HAND_RAISE, "david", frozenset({"david", "alice"})
    )
    assert transcript.event(0).annotations


def test_replica_has_no_reference_to_engine_transcript():
    # zéro référence au transcript moteur : les champs de la réplique ne
    # portent aucun `Transcript` (conception 2.7).
    transcript = make_transcript()
    replica = make_replica()
    transcript.add_locution("charlie", "Bonjour.")
    replica.add_locution("charlie", *locution_content("Bonjour."))
    assert all(not isinstance(value, Transcript) for value in vars(replica).values())


def test_replica_has_no_present_and_no_visibility_logic():
    # la réplique ne porte ni présent (effet interne du transcript, conception 3),
    # ni identification de participant, ni logique de visibilité (conception 2.7).
    replica = make_replica()
    for name in (
        "present",
        "marker",
        "participant_id",
        "is_visible",
        "commit_to",
        "truncate_to",
    ):
        assert not hasattr(replica, name), name
    assert not hasattr(replica, "locution_text_up_to")
    assert not hasattr(replica, "silence_elapsed_ticks")


def test_replica_add_and_extend_operations():
    # les opérations du cœur sur la réplique : ajout en queue, extension du
    # dernier événement, annotation sur le dernier tick (conception 2.7).
    replica = make_replica()
    event = replica.add_locution("charlie", *locution_content("J'aime les chatons"))
    assert event.text == "J'aime les chatons"
    assert event.duration_ticks == 7
    assert event.visibility == replica.all_participant_ids
    replica.extend_locution(*extension_content(" et les chats", "J'aime les chatons"))
    assert replica.event(0).text == "J'aime les chatons et les chats"
    silence = replica.add_silence(3)
    assert silence.duration_ticks == 3
    replica.extend_silence(41)
    assert replica.event(1).duration_ticks == 44
    annotation = replica.add_annotation(
        AnnotationType.HAND_RAISE, "david", frozenset({"david", "alice"})
    )
    assert annotation.author == "david"
    # l'annotation se rattache au dernier tick du silence : 44 - 1 = 43.
    assert replica.event(1).annotations[43] == [annotation]
    replica.add_event(
        EventType.ASIDE_START, payload={"participants": ["alice", "benjamin"]}
    )
    assert replica.event(2).type is EventType.ASIDE_START


def test_core_add_event_only_takes_aside_events():
    # locutions, silences et slots `SKIP` ont leur propre opération
    # (conception 2.4) ; le cœur est aussi celui des copies, qui n'ont pas
    # la validation du transcript du moteur.
    replica = make_replica()
    for type in (EventType.LOCUTION, EventType.SILENCE, EventType.SKIP):
        with pytest.raises(ValueError):
            replica.add_event(type)
    assert len(replica) == 0


def test_core_rejects_malformed_markers():
    replica = make_replica()
    replica.add_silence(2)
    for marker in (Marker(-2, 0), Marker(-1, 1), Marker(0, -1), Marker(5, -1)):
        with pytest.raises(ValueError):
            replica.delete_after(marker)
    assert replica.event(0).duration_ticks == 2


def test_core_stack_operations_on_an_empty_core():
    replica = make_replica()
    with pytest.raises(ValueError):
        replica.end_event(EndCause.TAKE_FLOOR, "alice")
    assert replica.remove_annotation(AnnotationType.HAND_RAISE, "alice") is None


def test_core_rejects_an_annotation_on_an_aside_event():
    replica = make_replica()
    replica.add_event(EventType.ASIDE_START, payload={"participants": ["alice"]})
    with pytest.raises(ValueError):
        replica.add_annotation(AnnotationType.HAND_RAISE, "charlie", frozenset({"charlie"}))


def test_core_add_locution_rejects_malformed_cuts():
    # Invariants structurels (conception 2.1) : le cœur reçoit le texte normalisé et
    # les bornes des ticks fermés — les bornes sont non vides, strictement
    # croissantes, la première dans le texte (pas de tick vide en tête),
    # la dernière ferme le texte. Le contenu (bornes == cut_points du
    # texte) est la responsabilité de la couche (conception 2.4, 2.7) : le cœur ne
    # recalcule rien.
    replica = make_replica()
    for cuts in ((), (3, 5), (5, 3), (0, 7), (8,), ()):
        with pytest.raises(ValueError):
            replica.add_locution("alice", "Bonjour", cuts)
    with pytest.raises(ValueError):
        replica.add_locution("alice", "", (0,))
    # La forme canonique est acceptée : (7,) = un seul tick, (2, 7) = deux.
    event = replica.add_locution("alice", "Bonjour", (7,))
    assert event.duration_ticks == 1
    assert replica.add_locution("benjamin", "Bonjour", (2, 7)).duration_ticks == 2
    assert replica.event(0).cuts == (7,)


def test_core_extend_locution_rejects_malformed_input():
    # La partie d'extension porte ses bornes de coupures (conception 2.1) : des
    # bornes non croissantes, à 0 ou ne fermant pas le texte sont refusées,
    # comme une partie vide. L'espace de tête n'est pas exigé par le cœur
    # (contrat du texte brut, transcript du moteur — voir le test intra-mot).
    replica = make_replica()
    with pytest.raises(ValueError):
        replica.extend_locution("Bonjour", (7,))
    replica.add_locution("alice", "Bonjour", (7,))
    for text, cuts in (
        (" et", (4,)),
        (" et", (1, 0)),
        (" et", (0, 3)),
        ("", ()),
    ):
        with pytest.raises(ValueError):
            replica.extend_locution(text, cuts)
    # un dernier événement non locution, ou un cœur vide : refusé.
    replica.add_silence(2)
    with pytest.raises(ValueError):
        replica.extend_locution(" et", (0, 3))
    with pytest.raises(ValueError):
        make_replica().extend_locution(" et", (0, 3))


def test_core_extend_locution_accepts_an_intra_word_tick():
    # La diffusion tick par tick de la voie réactive prolonge la réplique
    # d'un tick à la fois, intra-mot compris : « B|onj|our.| » arrive en
    # `B|`, `onj|`, `our.|` — le cœur reçoit du contenu canonique, le
    # contrat d'espace de tête porte sur le texte brut (transcript du moteur).
    replica = make_replica()
    replica.add_locution("alice", "B", (1,))
    replica.extend_locution("onj", (3,))
    replica.extend_locution("our.", (4,))
    event = replica.event(0)
    assert event.text == "Bonjour."
    assert event.cuts == (1, 4, 8)
    assert event.ticks == ["B", "onj", "our."]
    # le contenu converge avec la locution ajoutée d'un coup
    assert (event.text, event.cuts) == locution_content("Bonjour.")


def test_core_extend_locution_shifts_chunk_cuts():
    # La partie porte l'espace de tête et ses coupures (conception 2.4, 2.1) : les
    # coupures de la partie sont strictement positives dans son espace de
    # tête — sa borne de tête n'est pas une coupure de la partie, c'est la
    # coupure finale de la base qui la couvre (convention des bornes,
    # conception 2.1) — et le cœur les décale de la longueur de la base : la coupure
    # finale de la base devient coupure interne, la nouvelle coupure
    # finale ferme le nouveau dernier tick. Aucun recalcul de coupure
    # (conception 2.7).
    replica = make_replica()
    replica.add_locution("alice", "Bonjour", (7,))
    replica.extend_locution(" et", (3,))
    event = replica.event(0)
    assert event.text == "Bonjour et"
    assert event.cuts == (7, 10)
    assert event.duration_ticks == 2
    # une deuxième extension décale de la nouvelle longueur.
    replica.extend_locution(" allez", (4, 6))
    assert replica.event(0).text == "Bonjour et allez"
    assert replica.event(0).cuts == (7, 10, 14, 16)
    assert replica.event(0).duration_ticks == 4


def test_replica_data_checks():
    # les contrôles de données du cœur (pas de validation d'état) : durée
    # strictement positive, contenu canonique de la locution (conception 2.1),
    # rattachement aux seuls événements locution/silence, transcript non
    # vide.
    replica = make_replica()
    with pytest.raises(ValueError):
        replica.add_silence(0)
    with pytest.raises(ValueError):
        replica.extend_locution(" sans espace", (1, 2))
    with pytest.raises(ValueError):
        replica.add_annotation(
            AnnotationType.HAND_RAISE, "david", frozenset({"david", "alice"})
        )
    silence = make_replica()
    silence.add_silence(2)
    with pytest.raises(ValueError):
        silence.extend_silence(0)
    locution = make_replica()
    locution.add_locution("charlie", *locution_content("Bonjour."))
    with pytest.raises(ValueError):
        locution.extend_locution("et les chats", (0, 10))
    with pytest.raises(ValueError):
        locution.extend_silence(1)


def test_replica_truncation_applies_transcript_marker_as_is():
    # troncature au marqueur du transcript (III.2) tel quel, sans
    # conversion : la réplique tronque son propre événement (conception 2.7).
    transcript = make_transcript()
    replica = make_replica()
    transcript.add_locution("charlie", "J'aime les chatons")
    replica.add_locution("charlie", *locution_content("J'aime les chatons"))
    transcript.delete_after(Marker(event_index=0, boundary=2))
    replica.delete_after(Marker(event_index=0, boundary=2))
    assert replica.event(0).text == "J'aime"
    assert replica.event(0).cuts == transcript.event(0).cuts
    assert replica.event(0).duration_ticks == 2


def test_replica_truncation_drops_annotations_beyond_cut():
    # les annotations du tick coupé et au-delà sont jetées par la
    # troncature (conception 2.4), comme sur le transcript moteur.
    transcript = make_transcript()
    replica = make_replica()
    transcript.add_locution("charlie", "J'aime")
    transcript.add_annotation(
        AnnotationType.HAND_RAISE, "david", transcript.all_participant_ids
    )
    transcript.extend_locution(" les chatons")
    replica.add_locution("charlie", *locution_content("J'aime"))
    replica.add_annotation(
        AnnotationType.HAND_RAISE, "david", frozenset({"david", "alice"})
    )
    replica.extend_locution(*extension_content(" les chatons", "J'aime"))
    assert len(replica.event(0).annotations) == 1
    transcript.delete_after(Marker(event_index=0, boundary=1))
    replica.delete_after(Marker(event_index=0, boundary=1))
    assert replica.event(0).annotations == {}
    assert replica.event(0).text == "J"


def test_replica_truncation_beyond_replica_is_noop():
    # le marqueur est strictement au-delà de la queue de la réplique : la
    # réplique est entièrement avant la coupure — la troncature est un
    # no-op, la réplique est inchangée (III.2, conception 2.7).
    transcript = make_transcript()
    replica = make_replica()
    transcript.add_locution("charlie", "Bonjour.")  # ev0 : porté
    replica.add_locution("charlie", *locution_content("Bonjour."))
    transcript.add_locution("david", "Salut.")  # ev1 : non porté
    # coupure sur l'événement 1 (au-delà de la queue de la réplique) :
    # le transcript tronque sa locution, la réplique n'a rien à tronquer.
    transcript.delete_after(Marker(event_index=1, boundary=1))
    replica.delete_after(Marker(event_index=1, boundary=1))
    assert len(replica) == 1
    assert replica.event(0).text == "Bonjour."


def test_replica_truncation_at_empty_slot_drops_what_follows():
    # le marqueur pointe sur un slot vide (événement non porté) à la tête
    # de la réplique : le slot est supprimé (tick 0) et les événements
    # portés qui suivent — au-delà de la coupure — sont supprimés (conception 2.7).
    transcript = make_transcript()
    replica = make_replica()
    transcript.add_locution("charlie", "Bonjour.")  # ev0 : porté
    replica.add_locution("charlie", *locution_content("Bonjour."))
    transcript.add_locution(
        "alice", "Psst.", visibility=frozenset({"alice", "benjamin"})
    )  # ev1 : non porté
    replica.skip_event()
    transcript.add_locution("david", "Et vous ?")  # ev2 : porté
    replica.add_locution("david", *locution_content("Et vous ?"))
    # coupure au début de l'événement 1 (slot vide) : tout ce qui suit la
    # coupure est supprimé de part et d'autre.
    transcript.delete_after(Marker(event_index=1, boundary=0))
    replica.delete_after(Marker(event_index=1, boundary=0))
    assert len(replica) == 1
    assert replica.event(0).text == "Bonjour."


def test_replica_truncation_keeps_empty_slot_when_cut_at_its_end():
    # le marqueur pointe sur un slot SKIP (durée 0) : le slot est conservé
    # (aucun contenu à tronquer), la suite est supprimée (conception 2.7) — la borne
    # de tick du marqueur, valide sur le transcript moteur (« Psst. » est un
    # tick), est sautée pour le slot SKIP.
    transcript = make_transcript()
    replica = make_replica()
    transcript.add_locution("charlie", "Bonjour.")
    replica.add_locution("charlie", *locution_content("Bonjour."))
    transcript.add_locution(
        "alice", "Psst.", visibility=frozenset({"alice", "benjamin"})
    )
    replica.skip_event()
    transcript.add_locution("david", "Et vous ?")
    replica.add_locution("david", *locution_content("Et vous ?"))
    # coupure à la fin de l'événement 1 (un tick) :
    # le slot SKIP est gardé, l'événement 2 est supprimé.
    transcript.delete_after(Marker(event_index=1, boundary=1))
    replica.delete_after(Marker(event_index=1, boundary=1))
    assert len(replica) == 2
    assert replica.events[0].type is EventType.LOCUTION
    assert replica.events[1].type is EventType.SKIP


def test_replica_truncation_rejects_marker_beyond_event_content():
    # le marqueur dépasse le contenu de l'événement porté : refusé, comme
    # sur le transcript moteur (conception 2.1).
    transcript = make_transcript()
    replica = make_replica()
    transcript.add_locution("charlie", "Bonjour.")
    replica.add_locution("charlie", *locution_content("Bonjour."))
    with pytest.raises(ValueError):
        replica.delete_after(Marker(event_index=0, boundary=99))


def test_replica_start_tick_follows_replica_timeline():
    # la position absolue de la réplique suit sa propre ligne de temps —
    # la somme des durées des événements portés : un slot vide ne porte
    # pas de durée (conception 2.7).
    transcript = make_transcript()
    replica = make_replica()
    transcript.add_locution("charlie", "Bonjour.")  # 2 ticks
    replica.add_locution("charlie", *locution_content("Bonjour."))
    transcript.add_locution(
        "alice", "Psst.", visibility=frozenset({"alice", "benjamin"})
    )  # 1 tick, non porté
    replica.skip_event()
    transcript.add_locution("david", "Et vous ?")
    replica.add_locution("david", *locution_content("Et vous ?"))
    assert replica.absolute_tick(0) == 0
    # l'événement 2 de la réplique démarre après l'événement 0 porté : le
    # slot vide n'ajoute pas de durée.
    assert replica.absolute_tick(2) == transcript.event(0).duration_ticks
    assert transcript.absolute_tick(2) == replica.absolute_tick(2) + 1


def test_replica_state_is_state_of_carried_content():
    # conception 2.6 : l'état de la réplique est l'état de son contenu — l'état
    # PERÇU par le participant, filtré par la diffusion. La réplique vide
    # est à l'état initial.
    replica = make_replica()
    assert replica.state == INITIAL_STATE
    # une main levée à visibilité {david, alice} : la réplique de David
    # (qui porte l'annotation) la voit, celle de Benjamin (qui ne la
    # porte pas) non — deux états divergents, aucune référence au moteur.
    transcript = make_transcript()
    transcript.add_silence(2)
    replica_david = make_replica()
    replica_benjamin = make_replica()
    replica_david.add_silence(2)
    replica_benjamin.add_silence(2)
    transcript.add_annotation(
        AnnotationType.HAND_RAISE, "david", frozenset({"david", "alice"})
    )
    # l'annotation est diffusée à David (visible) et non à Benjamin :
    # la réplique de Benjamin ne la porte pas.
    replica_david.add_annotation(
        AnnotationType.HAND_RAISE, "david", frozenset({"david", "alice"})
    )
    assert replica_david.state.hands_raised == frozenset({"david"})
    assert replica_benjamin.state == INITIAL_STATE


def test_replica_state_includes_speculation_and_rolls_back():
    # conception 2.6, voie LLM : la réplique porte le contenu commité et spéculatif —
    # son état inclut les effets spéculatifs, et la troncature de la
    # réplique (pari raté, III.3) replie son état.
    replica = make_replica()
    replica.add_locution("alice", *locution_content("Allons au marché."))
    # spéculation : un silence anticipé portant la main levée de Charlie —
    # la réplique ne valide pas, le moteur a validé avant de diffuser.
    replica.add_silence(10)
    replica.add_annotation(
        AnnotationType.HAND_RAISE, "charlie", frozenset({"charlie", "alice"})
    )
    assert replica.state.hands_raised == frozenset({"charlie"})
    # le pari est raté : la coupure jette le silence spéculatif —
    # l'état est replié, la main n'est plus levée.
    replica.delete_after(Marker(event_index=0, boundary=len(replica.event(0).ticks)))
    assert replica.state == INITIAL_STATE
    assert len(replica) == 1


def test_replica_event_state_snapshot_is_replica_state_at_insertion():
    # conception 2.6 : le snapshot `event.state` d'un événement de la réplique est
    # l'état de la réplique à son insertion — invariant ensuite (conception 2.6).
    transcript = make_transcript()
    replica = make_replica()
    transcript.add_silence(2)
    replica.add_silence(2)
    transcript.add_annotation(
        AnnotationType.HAND_RAISE, "david", frozenset({"david", "alice"})
    )
    replica.add_annotation(
        AnnotationType.HAND_RAISE, "david", frozenset({"david", "alice"})
    )
    # la locution ajoutée ensuite snapshot l'état de la réplique AVANT
    # elle (main de David levée), et ce snapshot est invariant.
    transcript.add_locution("charlie", "Bonsoir.")
    first = replica.add_locution("charlie", *locution_content("Bonsoir."))
    assert first.state.hands_raised == frozenset({"david"})
    replica.add_silence(1)
    assert replica.event(1).state.hands_raised == frozenset({"david"})
    assert first.state == replica.event(1).state
    assert first.state != INITIAL_STATE


def test_replica_state_at_traverses_the_skip_hole():
    # conception 2.7, 2.6 : le slot SKIP porte l'état perçu du préfixe — `state_at`
    # est total sur la frontière du trou (i, 0) et refuse le tick
    # fantôme (i, t > 0) : la durée du slot est 0 (conception 2.1).
    transcript = make_transcript()
    replica = make_replica()
    transcript.add_silence(2)
    replica.add_silence(2)
    transcript.add_annotation(
        AnnotationType.HAND_RAISE, "david", frozenset({"david", "alice"})
    )
    replica.add_annotation(
        AnnotationType.HAND_RAISE, "david", frozenset({"david", "alice"})
    )
    # l'événement 1 n'est pas porté par la réplique : slot SKIP portant
    # l'état perçu (main de David levée).
    transcript.add_locution(
        "alice", "Psst.", visibility=frozenset({"alice", "benjamin"})
    )
    replica.skip_event()
    assert replica.event(1).type is EventType.SKIP
    assert replica.event(1).duration_ticks == 0
    assert replica.event(1).state.hands_raised == frozenset({"david"})
    # la frontière du trou : l'état perçu du préfixe porté.
    assert replica.state_at(Marker(event_index=1, boundary=0)).hands_raised == frozenset(
        {"david"}
    )
    # un tick dans le trou : pas d'espace de marqueur au-delà de la
    # frontière (durée 0).
    with pytest.raises(ValueError):
        replica.state_at(Marker(event_index=1, boundary=1))
    # au-delà de la queue : le refus existant est conservé.
    with pytest.raises(ValueError):
        replica.state_at(Marker(event_index=3, boundary=0))


def test_replica_delete_after_on_skip_slot():
    # conception 2.7 : la sémantique delete_after est un miroir slot-par-slot —
    # Marker(i, 0) supprime le slot SKIP et la suite ; Marker(i, t > 0)
    # garde le slot (aucun contenu à tronquer) et supprime la suite : la
    # borne de tick du marqueur est sautée pour le slot SKIP.
    transcript = make_transcript()
    replica = make_replica()
    transcript.add_locution("charlie", "Bonjour.")  # ev0 : porté
    replica.add_locution("charlie", *locution_content("Bonjour."))
    transcript.add_locution(
        "alice", "Psst.", visibility=frozenset({"alice", "benjamin"})
    )  # ev1 : SKIP
    replica.skip_event()
    transcript.add_locution("david", "Et vous ?")  # ev2 : porté
    replica.add_locution("david", *locution_content("Et vous ?"))
    # un marqueur au-delà de la durée de l'événement du transcript
    # (un tick) : valide sur la réplique dont le slot est
    # SKIP — le slot est gardé, la suite est supprimée, aucune exception.
    replica.delete_after(Marker(event_index=1, boundary=3))
    assert len(replica) == 2
    assert replica.events[1].type is EventType.SKIP
    # marqueur à la tête du slot : le slot et la suite sont supprimés.
    replica2 = make_replica()
    replica2.add_locution("charlie", *locution_content("Bonjour."))
    replica2.skip_event()
    replica2.add_locution("david", *locution_content("Et vous ?"))
    replica2.delete_after(Marker(event_index=1, boundary=0))
    assert len(replica2) == 1
    assert replica2.events[0].text == "Bonjour."


def test_replica_skip_slot_density_and_timeline():
    # conception 2.7 : la réplique reste dense — le slot SKIP occupe son index du
    # transcript et ne contribue à aucune durée : le `start_tick` de
    # l'événement après le trou est la somme des durées portées.
    transcript = make_transcript()
    replica = make_replica()
    transcript.add_locution("charlie", "Bonjour.")  # 2 ticks
    replica.add_locution("charlie", *locution_content("Bonjour."))
    transcript.add_locution(
        "alice", "Psst.", visibility=frozenset({"alice", "benjamin"})
    )  # 1 tick, non porté
    replica.skip_event()
    transcript.add_locution("david", "Et vous ?")
    replica.add_locution("david", *locution_content("Et vous ?"))
    assert len(replica) == len(transcript) == 3
    assert [event.type for event in replica.events] == [
        EventType.LOCUTION,
        EventType.SKIP,
        EventType.LOCUTION,
    ]
    # la ligne de temps est celle de la réplique : le trou ne contribue
    # à aucune durée.
    assert replica.absolute_tick(0) == 0
    assert replica.absolute_tick(1) == 3
    assert replica.absolute_tick(2) == 3


def test_replica_delete_after_state_rollback_traverses_skip_slot():
    # conception 2.7, 2.6 : le repli d'état de `delete_after` se fait depuis le
    # dernier slot gardé — un slot SKIP porte l'état perçu du préfixe :
    # une coupure posée après le trou replie sur l'état porté par le
    # slot, pas sur l'état spéculatif jeté.
    replica = make_replica()
    replica.add_locution("alice", *locution_content("Allons au marché."))
    # l'événement suivant n'est pas porté par la réplique : slot SKIP.
    replica.skip_event()
    # spéculation : un silence portant la main levée de Charlie — la
    # réplique ne valide pas, le moteur a validé avant de diffuser.
    replica.add_silence(10)
    replica.add_annotation(
        AnnotationType.HAND_RAISE, "charlie", frozenset({"charlie", "alice"})
    )
    assert replica.state.hands_raised == frozenset({"charlie"})
    # le pari est raté : la coupure à la tête du silence — le dernier
    # slot gardé est le slot SKIP : l'état replié est l'état perçu
    # snapshoté par le slot (la main n'est plus levée).
    replica.delete_after(Marker(event_index=2, boundary=0))
    assert len(replica) == 2
    assert replica.events[1].type is EventType.SKIP
    assert replica.events[1].state == INITIAL_STATE
    assert replica.state == INITIAL_STATE


def test_replica_removes_an_annotation_it_carries_and_ignores_the_others():
    replica = make_replica()
    everyone = frozenset({"alice", "benjamin", "charlie", "david"})
    replica.add_silence(2, visibility=everyone)
    replica.add_annotation(AnnotationType.HAND_RAISE, "charlie", everyone)
    remove = ReplicaOperation(
        ReplicaOperationKind.REMOVE_ANNOTATION, (AnnotationType.HAND_RAISE, "charlie")
    )
    apply_to_core(replica, remove)
    assert replica.event(0).annotations == {}
    assert replica.state.hands_raised == frozenset()
    # une annotation que la copie ne porte pas, ou un dernier slot SKIP
    assert replica.remove_annotation(AnnotationType.HAND_RAISE, "charlie") is None
    replica.skip_event()
    assert replica.remove_annotation(AnnotationType.HAND_RAISE, "charlie") is None
