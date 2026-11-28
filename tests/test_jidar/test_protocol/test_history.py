"""L'histoire d'une partie en opérations de copie (conception 3.2, 4.7) :
reconstruction entière ou vue d'un participant, écriture JSON, retour à
l'instant d'une décision."""

import json

import pytest

from jidar.protocol import ReplicaOperation, ReplicaOperationKind
from jidar.protocol.history import (
    decode_operations,
    decode_participants,
    encode_operations,
    encode_participants,
    history_operations,
    rebuild,
)
from jidar.transcript import AnnotationType, Document, EndCause, Marker
from test_jidar.test_engine.helpers import PEOPLE
from test_jidar.test_engine.test_random_games import play
from test_jidar.test_transcript.helpers import (
    follow_locution,
    follow_silence,
    make_participants,
    make_transcript,
)


def through_json(operations):
    return decode_operations(json.loads(json.dumps(encode_operations(operations))))


@pytest.mark.parametrize("llm_game_master", [False, True])
@pytest.mark.parametrize("seed", range(12))
def test_the_history_rebuilds_the_transcript_and_each_replica(seed, llm_game_master):
    engine, pilot, humans, llms = play(seed, 20.0, llm_game_master)
    transcript = engine.transcript
    core = rebuild(PEOPLE, through_json(history_operations(transcript)))
    assert core.events == transcript.events
    assert core.state == transcript.state
    for llm in llms:
        for job in pilot.pending(llm.participant_id):
            if hasattr(job, "operation"):
                llm.apply(job.operation)
        replica = rebuild(PEOPLE, through_json(history_operations(transcript,
                                                                  llm.participant_id)))
        assert replica.events == llm.replica.events


def test_documents_and_payloads_go_through_json():
    transcript = make_transcript()
    transcript.add_document(Document("carte", "Le nord est en haut.", {"title": "Carte"}))
    follow_locution(transcript, "alice", "Voici la carte")
    transcript.add_annotation(AnnotationType.DOCUMENT_GRANT, "alice",
                              payload={"document_id": "carte", "participants": ["benjamin"]})
    transcript.end_event(EndCause.STOP_SPEAKING, "alice")
    operations = through_json(history_operations(transcript))
    core = rebuild(make_participants(), operations)
    assert core.events == transcript.events
    assert core.document("carte") == transcript.document("carte")
    assert core.state == transcript.state


def test_a_viewer_gets_neither_documents_nor_unseen_annotations():
    transcript = make_transcript()
    transcript.add_document(Document("carte", "…"))
    follow_locution(transcript, "alice", "Bonjour à tous")
    transcript.add_annotation(AnnotationType.ASIDE_REQUEST, "benjamin")  # vue du seul MJ
    kinds = [op.kind for op in history_operations(transcript, "charlie")]
    assert ReplicaOperationKind.ADD_DOCUMENT not in kinds
    assert ReplicaOperationKind.ADD_ANNOTATION not in kinds


def test_ticks_go_in_pieces_up_to_each_annotation():
    transcript = make_transcript()
    follow_silence(transcript, 10)
    transcript.add_annotation(AnnotationType.HAND_RAISE, "benjamin")
    transcript.extend_silence(5)
    kinds = [(op.kind.name, op.data[:1]) for op in history_operations(transcript)]
    assert kinds == [("ADD_SILENCE", (0,)), ("EXTEND_SILENCE", (10,)),
                     ("ADD_ANNOTATION", (AnnotationType.HAND_RAISE,)),
                     ("EXTEND_SILENCE", (5,))]


def test_participants_and_markers_go_through_json():
    assert decode_participants(json.loads(json.dumps(encode_participants(PEOPLE)))) == PEOPLE
    truncation = ReplicaOperation(ReplicaOperationKind.TRUNCATE, (Marker(3, 4),))
    assert through_json([truncation]) == [truncation]


def test_badly_written_operations_are_refused():
    with pytest.raises(ValueError):
        decode_operations([["pas_une_operation"]])
    with pytest.raises(ValueError):
        decode_operations([["add_silence", {"$inconnu": 1}]])
    with pytest.raises(ValueError):
        encode_operations([ReplicaOperation(ReplicaOperationKind.ADD_EVENT, (object(),))])


# --- retour à l'instant d'une décision ------------------------------------------


def test_rewinding_drops_what_is_played_at_the_frontier():
    """Une décision à une frontière ne voit pas ce qui s'y joue (spec III.2) :
    les annotations qui la ferment, la fin de l'événement."""
    transcript = make_transcript()
    follow_locution(transcript, "alice", "J'aime les chats")
    transcript.add_annotation(AnnotationType.HAND_RAISE, "benjamin")
    transcript.end_event(EndCause.TAKE_FLOOR, "charlie")
    follow_locution(transcript, "charlie", "Moi aussi")
    end = transcript.event(0).duration_ticks
    core = rebuild(make_participants(), history_operations(transcript))
    core.rewind_to(Marker(0, end))
    assert len(core) == 1
    event = core.event(0)
    assert (event.text, event.end, event.annotations) == ("J'aime les chats", None, {})
    assert core.state.hands_raised == frozenset()


def test_rewinding_inside_an_event_keeps_what_comes_before():
    transcript = make_transcript()
    follow_locution(transcript, "alice", "J'aime")
    transcript.add_annotation(AnnotationType.HAND_RAISE, "benjamin")  # ferme le tick 2
    transcript.extend_locution(" les chatons")
    transcript.add_annotation(AnnotationType.HAND_RAISE, "denis")
    core = rebuild(make_participants(), history_operations(transcript))
    core.rewind_to(Marker(0, 4))  # la main de Benjamin est avant : gardée
    assert core.event(0).text == "J'aime l"
    assert core.state.hands_raised == frozenset({"benjamin"})
    core.rewind_to(Marker(0, 3))  # elle ferme la frontière 3 : retirée
    assert core.state.hands_raised == frozenset()
