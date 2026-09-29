"""La réplique d'un participant : une instance dense du cœur (A.24).

La réplique est mise à jour par les opérations du cœur : le moteur filtre
avant d'appeler les participants (événement porté → opération d'ajout,
événement non porté → `skip_event`), et la troncature du transcript
moteur s'applique à la réplique telle quelle au marqueur du transcript
(III.2). La réplique ne porte ni présent, ni identification de
participant, ni logique de visibilité : elle est totalement rendable.
Elle porte l'état de son contenu — l'état perçu par le participant (A.25).
Aucun test du filtrage ici — le filtrage est un point du moteur (A.24).
"""

import pytest

from jidar.transcript.model import (
    INITIAL_STATE,
    AnnotationType,
    EventType,
    Marker,
    Participant,
    ParticipantRole,
    Transcript,
    TranscriptCore,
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


def make_replica():
    return TranscriptCore(make_participants())


def test_replica_is_dense_and_aligned_with_transcript_indices():
    # densité : un slot par événement du transcript, la position est
    # l'index du transcript — `None` pour l'événement non porté (A.24).
    transcript = make_transcript()
    replica = make_replica()
    transcript.add_locution("charlie", "Bonjour.")  # ev0 : porté
    replica.add_locution("charlie", "Bonjour.")
    transcript.add_locution(
        "charlie", "Un secret.", visibility=frozenset({"charlie", "alice"})
    )  # ev1 : non porté par la réplique
    replica.skip_event()
    transcript.add_locution("david", "Et vous ?")  # ev2 : porté
    replica.add_locution("david", "Et vous ?")
    assert [e is not None for e in replica.events] == [True, False, True]
    assert len(replica) == 3
    # l'alignement des index : la réplique porte l'événement 2 du
    # transcript au slot 2, avec le même contenu.
    assert replica.event(2).speaker == transcript.event(2).speaker
    assert replica.event(2).text == transcript.event(2).text


def test_replica_holds_local_copies():
    # autonomie : les événements de la réplique sont des objets
    # indépendants — le moteur transmet les opérations, pas les objets
    # (A.24) ; ni l'extension ni l'annotation du transcript ne se
    # propagent.
    transcript = make_transcript()
    replica = make_replica()
    transcript.add_locution("charlie", "J'aime")
    replica.add_locution("charlie", "J'aime")
    assert replica.event(0) is not transcript.event(0)
    transcript.extend_locution(" les chatons")
    assert replica.event(0).text == "J'aime"
    replica.extend_locution(" les chatons")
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
    # portent aucun `Transcript` (A.24).
    transcript = make_transcript()
    replica = make_replica()
    transcript.add_locution("charlie", "Bonjour.")
    replica.add_locution("charlie", "Bonjour.")
    assert all(not isinstance(value, Transcript) for value in vars(replica).values())


def test_replica_has_no_present_and_no_visibility_logic():
    # la réplique ne porte ni présent (effet interne du transcript, A.23),
    # ni identification de participant, ni logique de visibilité (A.24).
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
    # dernier événement, annotation sur le dernier tick (A.24).
    replica = make_replica()
    event = replica.add_locution("charlie", "J'aime les chatons")
    assert event.text == "J'aime les chatons"
    assert event.duration_ticks == 7
    assert event.visibility == replica.all_participant_ids
    replica.extend_locution(" et les chats")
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
        EventType.ASIDE_START, visibility=frozenset({"alice", "benjamin"}),
        payload={"participants": ["alice", "benjamin"]},
    )
    assert replica.event(2).type is EventType.ASIDE_START


def test_replica_data_checks():
    # les contrôles de données du cœur (pas de validation d'état) : durée
    # strictement positive, frontière de mot, rattachement aux seuls
    # événements locution/silence, transcript non vide.
    replica = make_replica()
    with pytest.raises(ValueError):
        replica.add_silence(0)
    with pytest.raises(ValueError):
        replica.extend_locution("sans espace de tête")
    with pytest.raises(ValueError):
        replica.add_annotation(
            AnnotationType.HAND_RAISE, "david", frozenset({"david", "alice"})
        )
    silence = make_replica()
    silence.add_silence(2)
    with pytest.raises(ValueError):
        silence.extend_silence(0)
    locution = make_replica()
    locution.add_locution("charlie", "Bonjour.")
    with pytest.raises(ValueError):
        locution.extend_silence(1)


def test_replica_truncation_applies_transcript_marker_as_is():
    # troncature au marqueur du transcript (III.2) tel quel, sans
    # conversion : la réplique tronque son propre événement (A.24).
    transcript = make_transcript()
    replica = make_replica()
    transcript.add_locution("charlie", "J'aime les chatons")
    replica.add_locution("charlie", "J'aime les chatons")
    transcript.delete_after(Marker(event_index=0, tick=2))
    replica.delete_after(Marker(event_index=0, tick=2))
    assert replica.event(0).text == "J'aime"
    assert replica.event(0).cuts == transcript.event(0).cuts
    assert replica.event(0).duration_ticks == 2


def test_replica_truncation_drops_annotations_beyond_cut():
    # les annotations du tick coupé et au-delà sont jetées par la
    # troncature (A.17), comme sur le transcript moteur.
    transcript = make_transcript()
    replica = make_replica()
    transcript.add_locution("charlie", "J'aime")
    transcript.add_annotation(
        AnnotationType.HAND_RAISE, "david", transcript.all_participant_ids
    )
    transcript.extend_locution(" les chatons")
    replica.add_locution("charlie", "J'aime")
    replica.add_annotation(
        AnnotationType.HAND_RAISE, "david", frozenset({"david", "alice"})
    )
    replica.extend_locution(" les chatons")
    assert len(replica.event(0).annotations) == 1
    transcript.delete_after(Marker(event_index=0, tick=1))
    replica.delete_after(Marker(event_index=0, tick=1))
    assert replica.event(0).annotations == {}
    assert replica.event(0).text == "J"


def test_replica_truncation_beyond_replica_is_noop():
    # le marqueur est strictement au-delà de la queue de la réplique : la
    # réplique est entièrement avant la coupure — la troncature est un
    # no-op, la réplique est inchangée (III.2, A.24).
    transcript = make_transcript()
    replica = make_replica()
    transcript.add_locution("charlie", "Bonjour.")  # ev0 : porté
    replica.add_locution("charlie", "Bonjour.")
    transcript.add_locution("david", "Salut.")  # ev1 : non porté
    # coupure sur l'événement 1 (au-delà de la queue de la réplique) :
    # le transcript tronque sa locution, la réplique n'a rien à tronquer.
    transcript.delete_after(Marker(event_index=1, tick=1))
    replica.delete_after(Marker(event_index=1, tick=1))
    assert len(replica) == 1
    assert replica.event(0).text == "Bonjour."


def test_replica_truncation_at_empty_slot_drops_what_follows():
    # le marqueur pointe sur un slot vide (événement non porté) à la tête
    # de la réplique : le slot est supprimé (tick 0) et les événements
    # portés qui suivent — au-delà de la coupure — sont supprimés (A.24).
    transcript = make_transcript()
    replica = make_replica()
    transcript.add_locution("charlie", "Bonjour.")  # ev0 : porté
    replica.add_locution("charlie", "Bonjour.")
    transcript.add_event(
        EventType.ASIDE_START,
        visibility=frozenset({"alice", "benjamin"}),
        payload={"participants": ["alice", "benjamin"]},
    )  # ev1 : non porté
    replica.skip_event()
    transcript.add_locution("david", "Et vous ?")  # ev2 : porté
    replica.add_locution("david", "Et vous ?")
    # coupure au début de l'événement 1 (slot vide) : tout ce qui suit la
    # coupure est supprimé de part et d'autre.
    transcript.delete_after(Marker(event_index=1, tick=0))
    replica.delete_after(Marker(event_index=1, tick=0))
    assert len(replica) == 1
    assert replica.event(0).text == "Bonjour."


def test_replica_truncation_keeps_empty_slot_when_cut_at_its_end():
    # le marqueur pointe sur un slot vide à la fin de sa durée : le slot
    # vide est conservé (il occupe le temps de l'événement), la suite est
    # supprimée (A.24).
    transcript = make_transcript()
    replica = make_replica()
    transcript.add_locution("charlie", "Bonjour.")
    replica.add_locution("charlie", "Bonjour.")
    transcript.add_event(
        EventType.ASIDE_START,
        visibility=frozenset({"alice", "benjamin"}),
        payload={"participants": ["alice", "benjamin"]},
    )
    replica.skip_event()
    transcript.add_locution("david", "Et vous ?")
    replica.add_locution("david", "Et vous ?")
    # coupure à la fin de l'événement 1 (un tick : événement instantané) :
    # le slot vide est gardé, l'événement 2 est supprimé.
    transcript.delete_after(Marker(event_index=1, tick=1))
    replica.delete_after(Marker(event_index=1, tick=1))
    assert len(replica) == 2
    assert replica.events[0] is not None
    assert replica.events[1] is None


def test_replica_truncation_rejects_marker_beyond_event_content():
    # le marqueur dépasse le contenu de l'événement porté : refusé, comme
    # sur le transcript moteur (A.19).
    transcript = make_transcript()
    replica = make_replica()
    transcript.add_locution("charlie", "Bonjour.")
    replica.add_locution("charlie", "Bonjour.")
    with pytest.raises(ValueError):
        replica.delete_after(Marker(event_index=0, tick=99))


def test_replica_start_tick_follows_replica_timeline():
    # la position absolue de la réplique suit sa propre ligne de temps —
    # la somme des durées des événements portés : un slot vide ne porte
    # pas de durée (A.24).
    transcript = make_transcript()
    replica = make_replica()
    transcript.add_locution("charlie", "Bonjour.")  # 2 ticks
    replica.add_locution("charlie", "Bonjour.")
    transcript.add_event(
        EventType.ASIDE_START,
        visibility=frozenset({"alice", "benjamin"}),
        payload={"participants": ["alice", "benjamin"]},
    )  # 1 tick, non porté
    replica.skip_event()
    transcript.add_locution("david", "Et vous ?")
    replica.add_locution("david", "Et vous ?")
    assert replica.absolute_tick(0) == 0
    # l'événement 2 de la réplique démarre après l'événement 0 porté : le
    # slot vide n'ajoute pas de durée.
    assert replica.absolute_tick(2) == transcript.event(0).duration_ticks
    assert transcript.absolute_tick(2) == replica.absolute_tick(2) + 1


def test_replica_state_is_state_of_carried_content():
    # A.25 : l'état de la réplique est l'état de son contenu — l'état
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
    # A.25, voie LLM : la réplique porte le contenu commité et spéculatif —
    # son état inclut les effets spéculatifs, et la troncature de la
    # réplique (pari raté, III.3) replie son état.
    replica = make_replica()
    replica.add_locution("alice", "Allons au marché.")
    # spéculation : un silence anticipé portant la main levée de Charlie —
    # la réplique ne valide pas, le moteur a validé avant de diffuser.
    replica.add_silence(10)
    replica.add_annotation(
        AnnotationType.HAND_RAISE, "charlie", frozenset({"charlie", "alice"})
    )
    assert replica.state.hands_raised == frozenset({"charlie"})
    # le pari est raté : la coupure jette le silence spéculatif —
    # l'état est replié, la main n'est plus levée.
    replica.delete_after(Marker(event_index=0, tick=len(replica.event(0).ticks)))
    assert replica.state == INITIAL_STATE
    assert len(replica) == 1


def test_replica_event_state_snapshot_is_replica_state_at_insertion():
    # A.25 : le snapshot `event.state` d'un événement de la réplique est
    # l'état de la réplique à son insertion — invariant ensuite (A.22).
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
    first = replica.add_locution("charlie", "Bonsoir.")
    assert first.state.hands_raised == frozenset({"david"})
    replica.add_silence(1)
    assert replica.event(1).state.hands_raised == frozenset({"david"})
    assert first.state == replica.event(1).state
    assert first.state != INITIAL_STATE
