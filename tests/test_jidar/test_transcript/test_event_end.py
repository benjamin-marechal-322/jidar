"""La fin d'un événement (spec I.2, conception 2.1, 2.4, 2.9) : l'action qui a
terminé une locution ou un silence, et son auteur."""

import pytest

from jidar.participant.operation import ReplicaOperation, ReplicaOperationKind, apply_to_core
from jidar.transcript.model import EndCause, EventEnd, EventType, Marker
from jidar.transcript.presentation import render_view
from test_jidar.test_transcript.helpers import locution_content, make_replica, make_transcript

TAKE_FLOOR = EndCause.TAKE_FLOOR


def test_an_event_has_no_end_while_it_lasts():
    transcript = make_transcript()
    silence = transcript.add_silence(3)
    assert silence.end is None
    end = transcript.end_event(TAKE_FLOOR, "charlie")
    assert silence.end == end == EventEnd(TAKE_FLOOR, "charlie")


def test_an_ended_event_cannot_be_extended_nor_ended_again():
    transcript = make_transcript()
    transcript.add_locution("charlie", "Bonjour,")
    transcript.end_event(EndCause.STOP_SPEAKING, "charlie")
    with pytest.raises(ValueError):
        transcript.extend_locution(" comment ?")
    with pytest.raises(ValueError):
        transcript.end_event(TAKE_FLOOR, "david")
    transcript.add_silence(2)
    transcript.end_event(TAKE_FLOOR, "david")
    with pytest.raises(ValueError):
        transcript.extend_silence(1)


def test_only_a_locution_or_a_silence_has_an_end():
    transcript = make_transcript()
    transcript.add_event(EventType.ASIDE_START, payload={"participants": ["alice"]})
    with pytest.raises(ValueError):
        transcript.end_event(EndCause.ASIDE_END, "alice")


def test_the_author_of_an_end_perceives_the_event():
    transcript = make_transcript()
    transcript.add_locution("alice", "Psst.", visibility=frozenset({"alice", "benjamin"}))
    with pytest.raises(ValueError):
        transcript.end_event(TAKE_FLOOR, "charlie")
    with pytest.raises(ValueError):
        transcript.end_event(TAKE_FLOOR, "inconnu")
    transcript.end_event(TAKE_FLOOR, "benjamin")


def test_a_truncated_event_loses_its_end_a_whole_one_keeps_it():
    transcript = make_transcript()
    transcript.add_locution("charlie", "Bonjour, comment allez-vous ?")
    transcript.end_event(EndCause.STOP_SPEAKING, "charlie")
    transcript.add_silence(5)
    duration = transcript.event(0).duration_ticks
    transcript.delete_after(Marker(event_index=0, boundary=duration))
    assert transcript.event(0).end == EventEnd(EndCause.STOP_SPEAKING, "charlie")
    transcript.delete_after(Marker(event_index=0, boundary=3))
    assert transcript.event(0).end is None
    transcript.end_event(TAKE_FLOOR, "david")
    assert transcript.event(0).end == EventEnd(TAKE_FLOOR, "david")


def test_a_replica_receives_the_end():
    replica = make_replica()
    replica.add_locution("charlie", *locution_content("Bonjour."))
    end = ReplicaOperation(ReplicaOperationKind.END_EVENT, (TAKE_FLOOR, "david"))
    apply_to_core(replica, end)
    assert replica.event(0).end == EventEnd(TAKE_FLOOR, "david")


@pytest.mark.parametrize(
    ("cause", "tag"),
    [
        (EndCause.TAKE_FLOOR, "[David coupe la parole]"),
        (EndCause.START_SILENCE, "[David s'interrompt]"),
        (EndCause.ASIDE_START, "[David commence un aparté]"),
        (EndCause.ASIDE_ADD, "[David modifie l'aparté]"),
        (EndCause.ASIDE_REMOVE, "[David modifie l'aparté]"),
        (EndCause.ASIDE_END, "[David termine l'aparté]"),
    ],
)
def test_an_interrupted_locution_ends_with_a_tag(cause, tag):
    # l'auteur n'importe pas au rendu : seule la cause choisit la balise
    replica = make_replica()
    replica.add_locution("charlie", *locution_content("Anticonstitu"))
    replica.end_event(cause, "david")
    assert render_view(replica, "alice") == f"[Charlie parle] Anticonstitu {tag}"


def test_a_natural_end_and_the_end_of_a_silence_render_nothing():
    replica = make_replica()
    replica.add_locution("charlie", *locution_content("Merci."))
    replica.end_event(EndCause.STOP_SPEAKING, "charlie")
    replica.add_silence(4)
    replica.end_event(TAKE_FLOOR, "david")
    assert render_view(replica, "alice") == "[Charlie parle] Merci.\n[Silence 0.4 s]"
