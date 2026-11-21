"""La fin d'un événement (spec I.2, conception 2.1, 2.4, 2.9) : l'action qui a
terminé une locution ou un silence, et son auteur."""

import pytest

from jidar.transcript.model import EndCause, EventEnd, EventType, Marker
from jidar.transcript.presentation import render_view
from test_jidar.test_transcript.helpers import (
    add_spoken,
    follow_locution,
    make_replica,
    make_transcript,
    open_aside,
)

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
        transcript.end_event(TAKE_FLOOR, "denis")
    transcript.add_silence(2)
    transcript.end_event(TAKE_FLOOR, "denis")
    with pytest.raises(ValueError):
        transcript.extend_silence(1)


def test_only_a_locution_or_a_silence_has_an_end():
    transcript = make_transcript()
    transcript.add_event(EventType.ASIDE_START, payload={"participants": ["alice"]})
    with pytest.raises(ValueError):
        transcript.end_event(EndCause.ASIDE_END, "alice")


def test_the_author_of_an_end_perceives_the_event():
    transcript = make_transcript()
    open_aside(transcript, {"alice", "benjamin"})
    follow_locution(transcript, "alice", "Psst.")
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
    transcript.end_event(TAKE_FLOOR, "denis")
    assert transcript.event(0).end == EventEnd(TAKE_FLOOR, "denis")


@pytest.mark.parametrize(
    ("cause", "tag"),
    [
        (EndCause.TAKE_FLOOR, "[Denis coupe la parole]"),
        (EndCause.START_SILENCE, "[Denis s'interrompt]"),
        (EndCause.ASIDE_START, "[Denis commence un aparté]"),
        (EndCause.ASIDE_ADD, "[Denis modifie l'aparté]"),
        (EndCause.ASIDE_REMOVE, "[Denis modifie l'aparté]"),
        (EndCause.ASIDE_END, "[Denis termine l'aparté]"),
    ],
)
def test_an_interrupted_locution_ends_with_a_tag(cause, tag):
    # l'auteur n'importe pas au rendu : seule la cause choisit la balise
    replica = make_replica()
    add_spoken(replica, "charlie", "Anticonstitu")
    replica.end_event(cause, "denis")
    assert render_view(replica, "alice") == f"[Charlie parle] Anticonstitu {tag}"


def test_a_natural_end_and_the_end_of_a_silence_render_nothing():
    replica = make_replica()
    add_spoken(replica, "charlie", "Merci.")
    replica.end_event(EndCause.STOP_SPEAKING, "charlie")
    replica.add_silence(4)
    replica.end_event(TAKE_FLOOR, "denis")
    assert render_view(replica, "alice") == "[Charlie parle] Merci.\n[Silence 0,4 s]"


# --- la cause d'une fin (E1a-4)


def test_only_the_speaker_ends_his_locution():
    transcript = make_transcript()
    transcript.add_locution("charlie", "Bonjour.")
    for cause in (EndCause.STOP_SPEAKING, EndCause.START_SILENCE):
        with pytest.raises(ValueError):
            transcript.end_event(cause, "benjamin")
    with pytest.raises(ValueError):
        transcript.end_event(TAKE_FLOOR, "charlie")  # il ne se coupe pas la parole
    with pytest.raises(ValueError):
        transcript.end_event(EndCause.ASIDE_START, "benjamin")  # réservé au MJ
    transcript.end_event(EndCause.START_SILENCE, "charlie")


def test_a_silence_ends_by_a_floor_or_an_aside_only():
    transcript = make_transcript()
    transcript.add_silence(2)
    for cause in (EndCause.STOP_SPEAKING, EndCause.START_SILENCE):
        with pytest.raises(ValueError):
            transcript.end_event(cause, "charlie")
    transcript.end_event(EndCause.ASIDE_START, "alice")


def test_an_end_needs_an_event():
    with pytest.raises(ValueError):
        make_transcript().end_event(TAKE_FLOOR, "charlie")


# --- la fin dit ce qui suit (E1a-4)


def test_nothing_follows_an_event_in_progress():
    transcript = make_transcript()
    transcript.add_silence(2)
    with pytest.raises(ValueError, match="en cours"):
        transcript.add_locution("charlie", "Bonjour.")


def test_the_end_says_what_follows():
    transcript = make_transcript()
    transcript.add_silence(2)
    transcript.end_event(TAKE_FLOOR, "charlie")
    for wrong in (lambda: transcript.add_silence(1), lambda: transcript.add_locution("denis")):
        with pytest.raises(ValueError, match="n'ouvre pas"):
            wrong()
    transcript.add_locution("charlie", "Bonjour.")
    transcript.end_event(EndCause.STOP_SPEAKING, "charlie")
    with pytest.raises(ValueError, match="n'ouvre pas"):
        transcript.add_locution("charlie")
    transcript.add_silence(1)
    transcript.end_event(EndCause.ASIDE_START, "alice")
    with pytest.raises(ValueError, match="n'ouvre pas"):
        transcript.add_silence(1)
    transcript.add_event(EventType.ASIDE_START, payload={"participants": ["alice"]})
    # un événement d'aparté est suivi d'un silence
    with pytest.raises(ValueError, match="silence"):
        transcript.add_locution("alice")
    transcript.add_silence(0)
