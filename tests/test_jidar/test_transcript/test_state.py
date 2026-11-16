"""L'état du jeu porté par les événements (conception 2.6) : états
successifs, validation des actions contre l'état, repli à la troncature."""

import pytest

from jidar.transcript.model import (
    INITIAL_STATE,
    AnnotationType,
    Document,
    Event,
    EventType,
    GameState,
    Marker,
)
from test_jidar.test_transcript.helpers import make_transcript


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
        transcript.add_event(EventType.ASIDE_ADD_PARTICIPANT)  # pendant l'aparté, sans payload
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


def test_state_at_inside_an_event_counts_the_annotations_up_to_the_boundary():
    # conception 2.6 : à une frontière intérieure, l'état compte les
    # annotations des ticks avant la frontière — celles de la frontière
    # comprises —, pas les suivantes. C'est l'état contre lequel une action à
    # cette frontière est validée.
    transcript = make_transcript()
    everyone = transcript.all_participant_ids
    transcript.add_silence(2)
    transcript.add_annotation(AnnotationType.HAND_RAISE, "charlie", everyone)  # frontière 2
    transcript.extend_silence(3)
    transcript.add_annotation(AnnotationType.HAND_RAISE, "benjamin", everyone)  # frontière 5
    transcript.extend_silence(3)
    assert transcript.state_at(Marker(0, 1)).hands_raised == frozenset()
    assert transcript.state_at(Marker(0, 2)).hands_raised == {"charlie"}
    assert transcript.state_at(Marker(0, 4)).hands_raised == {"charlie"}
    assert transcript.state_at(Marker(0, 5)).hands_raised == {"charlie", "benjamin"}
    assert transcript.state_at(Marker(0, 8)).hands_raised == {"charlie", "benjamin"}


def test_state_at_rejects_a_negative_boundary():
    transcript = make_transcript()
    transcript.add_silence(3)
    with pytest.raises(ValueError):
        transcript.state_at(Marker(event_index=0, boundary=-1))


def test_state_at_on_an_empty_transcript_only_takes_the_start_marker():
    # le domaine est l'index dans [-1, len) : `(0, 0)` désigne un événement
    # qui n'existe pas encore.
    transcript = make_transcript()
    assert transcript.state_at(Marker(event_index=-1, boundary=0)) is INITIAL_STATE
    with pytest.raises(ValueError):
        transcript.state_at(Marker(event_index=0, boundary=0))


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
