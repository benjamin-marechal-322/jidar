"""Le présent et la troncature (spec I.3, conception 2.4, 2.7) : commit,
suppression du futur anticipé, retrait d'une fin."""

import pytest

from jidar.transcript.model import (
    AnnotationType,
    EndCause,
    EventType,
    Marker,
)
from test_jidar.test_transcript.helpers import (
    follow_event,
    follow_locution,
    follow_silence,
    make_transcript,
)


def test_present_starts_before_first_event():
    transcript = make_transcript()
    assert transcript.present == Marker(event_index=-1, boundary=0)


def test_commit_to_advances_present():
    transcript = make_transcript()
    follow_locution(transcript, "charlie", "J'aime les chatons")
    transcript.commit_to(Marker(event_index=0, boundary=3))
    assert transcript.present == Marker(event_index=0, boundary=3)


def test_commit_to_is_monotonic():
    transcript = make_transcript()
    follow_locution(transcript, "charlie", "J'aime les chatons")
    transcript.commit_to(Marker(event_index=0, boundary=3))
    with pytest.raises(ValueError):
        transcript.commit_to(Marker(event_index=0, boundary=1))  # reculer
    with pytest.raises(ValueError):
        transcript.commit_to(Marker(event_index=-1, boundary=0))  # reculer au début


def test_commit_to_rejects_marker_outside_content():
    transcript = make_transcript()
    follow_locution(transcript, "charlie", "Bonjour.")
    with pytest.raises(ValueError):
        transcript.commit_to(Marker(event_index=5, boundary=0))  # événement inconnu
    with pytest.raises(ValueError):
        transcript.commit_to(Marker(event_index=0, boundary=99))  # au-delà du contenu
    with pytest.raises(ValueError):
        transcript.commit_to(Marker(event_index=0, boundary=-1))  # tick négatif


def test_commit_to_inside_silence_bounded_by_accumulated_duration():
    transcript = make_transcript()
    follow_silence(transcript, 5)
    transcript.commit_to(Marker(event_index=0, boundary=5))
    with pytest.raises(ValueError):
        transcript.commit_to(Marker(event_index=0, boundary=7))  # au-delà de l'accumulé
    # présent à la frontière exacte : la durée peut encore croître (conception 2.4)
    transcript.extend_silence(3)
    transcript.commit_to(Marker(event_index=0, boundary=8))


def test_delete_after_truncates_containing_event_and_drops_tail():
    transcript = make_transcript()
    follow_locution(transcript, "charlie", "J'aime les chatons")
    follow_locution(transcript, "denis", "J'aime les chiens")
    follow_locution(transcript, "alice", "J'aime les chats")
    transcript.delete_after(Marker(event_index=1, boundary=3))
    assert len(transcript) == 2
    assert transcript.event(0).text == "J'aime les chatons"
    assert transcript.event(1).text == "J'aime"
    assert transcript.event(1).ticks == ["", "J", "'aime"]


def test_delete_after_marker_at_event_start_drops_the_event():
    transcript = make_transcript()
    follow_locution(transcript, "charlie", "Bonjour.")
    follow_locution(transcript, "denis", "Salut.")
    follow_locution(transcript, "alice", "Bonsoir.")
    transcript.delete_after(Marker(event_index=1, boundary=0))
    assert len(transcript) == 1
    assert transcript.event(0).text == "Bonjour."
    # rien n'a été commité : le présent est toujours avant le premier événement
    assert transcript.present == Marker(event_index=-1, boundary=0)


def test_delete_after_keeps_annotations_before_cut():
    # l'annotation du dernier tick de l'événement tronqué est conservée :
    # son tick k (2) est strictement inférieur au nombre de ticks gardés (3).
    transcript = make_transcript()
    follow_locution(transcript, "charlie", "J'aime")
    # dernier tick dérivé de « J'aime » : 2 (après le tick d'ouverture)
    annotation = transcript.add_annotation(AnnotationType.HAND_RAISE, "denis")
    transcript.extend_locution(" les chatons")
    assert transcript.event(0).annotations == {2: [annotation]}
    transcript.delete_after(Marker(event_index=0, boundary=3))
    assert transcript.event(0).text == "J'aime"
    assert transcript.event(0).annotations == {2: [annotation]}


def test_delete_after_drops_annotations_beyond_cut():
    # l'annotation du tick coupé est jetée : k (7) n'est pas strictement
    # inférieur au nombre de ticks gardés (2).
    transcript = make_transcript()
    follow_locution(transcript, "charlie", "J'aime les chatons")
    transcript.add_annotation(AnnotationType.HAND_RAISE, "denis")  # dernier tick dérivé : 7
    transcript.delete_after(Marker(event_index=0, boundary=2))
    assert transcript.event(0).text == "J"
    assert transcript.event(0).annotations == {}


def test_delete_after_truncates_silence_duration():
    transcript = make_transcript()
    follow_silence(transcript, 10)
    follow_locution(transcript, "charlie", "Bonjour.")
    transcript.delete_after(Marker(event_index=0, boundary=4))
    assert transcript.event(0).duration_ticks == 4
    assert len(transcript) == 1


def test_delete_after_truncation_of_silence_keeps_positive_duration_or_drops():
    # conception 2.1 : la troncature d'un silence garde une durée >= 1 (tick >= 1) ou
    # supprime l'événement (tick 0) — jamais un silence sans durée.
    transcript = make_transcript()
    follow_silence(transcript, 5)
    transcript.delete_after(Marker(event_index=0, boundary=1))
    assert len(transcript) == 1
    assert transcript.event(0).duration_ticks == 1
    transcript.delete_after(Marker(event_index=0, boundary=0))
    assert len(transcript) == 0


def test_delete_after_at_the_end_of_an_aside_event_keeps_it():
    # un événement d'aparté dure un tick : le marqueur `(i, 1)` le garde
    # entier, avec son effet sur l'état.
    transcript = make_transcript()
    follow_silence(transcript, 2)
    follow_event(transcript, EventType.ASIDE_START, payload={"participants": ["alice"]})
    follow_silence(transcript, 3)
    transcript.delete_after(Marker(event_index=1, boundary=1))
    assert len(transcript) == 2
    assert transcript.event(1).type is EventType.ASIDE_START
    assert transcript.state.aside == frozenset({"alice"})


def test_delete_after_rejects_committed_content():
    transcript = make_transcript()
    follow_locution(transcript, "charlie", "J'aime les chatons")
    transcript.commit_to(Marker(event_index=0, boundary=4))
    with pytest.raises(ValueError):
        transcript.delete_after(Marker(event_index=0, boundary=2))  # avant le présent
    transcript.delete_after(Marker(event_index=0, boundary=4))  # au présent : autorisé
    assert transcript.event(0).text == "J'aime l"


def test_delete_after_normalizes_present_when_boundary_event_dropped():
    # le présent exactement au marqueur, si l'événement du marqueur est
    # supprimé, est réexprimé à la même position absolue : la fin de
    # l'événement précédent.
    transcript = make_transcript()
    follow_locution(transcript, "charlie", "Bonjour.")
    follow_locution(transcript, "denis", "Salut.")
    transcript.commit_to(Marker(event_index=0, boundary=3))  # "Bonjour." : 3 ticks
    transcript.delete_after(Marker(event_index=1, boundary=0))
    assert len(transcript) == 1
    assert transcript.present == Marker(event_index=0, boundary=3)


def test_delete_after_drops_entire_speculation():
    transcript = make_transcript()
    follow_locution(transcript, "charlie", "Bonjour.")
    follow_silence(transcript, 5)
    transcript.delete_after(Marker(event_index=-1, boundary=0))
    assert len(transcript) == 0
    assert transcript.present == Marker(event_index=-1, boundary=0)


def test_present_at_the_end_of_an_event_keeps_its_name():
    # conception 2.7 : à la fin d'un événement, le présent garde son nom quand
    # l'événement suivant arrive ; il n'avance que par `commit_to`
    transcript = make_transcript()
    follow_locution(transcript, "charlie", "Bonjour.")  # 4 ticks
    assert transcript.present == Marker(event_index=-1, boundary=0)
    transcript.commit_to(Marker(event_index=0, boundary=4))
    assert transcript.present == Marker(event_index=0, boundary=4)
    follow_silence(transcript, 5)
    assert transcript.present == Marker(event_index=0, boundary=4)
    transcript.delete_after(Marker(event_index=0, boundary=4))
    assert transcript.present == Marker(event_index=0, boundary=4)
    follow_silence(transcript, 5)
    transcript.commit_to(Marker(event_index=1, boundary=2))
    with pytest.raises(ValueError):
        transcript.delete_after(Marker(event_index=0, boundary=4))


def test_remove_end_of_the_last_event():
    # conception 4.4 : une coupure remplace une fin pas encore diffusée — celle
    # du dernier événement, qui part avec l'ouverture du suivant (spec I.3)
    transcript = make_transcript()
    follow_locution(transcript, "charlie", "Bonjour.")  # 4 ticks
    with pytest.raises(ValueError):
        transcript.remove_end()  # pas de fin
    end = transcript.end_event(EndCause.STOP_SPEAKING, "charlie")
    transcript.commit_to(Marker(event_index=0, boundary=4))
    assert transcript.remove_end() == end
    assert transcript.event(0).end is None
