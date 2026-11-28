"""Vue d'ensemble (conception 2.9) : le texte, et ses morceaux datés.

Les tests construisent une copie par les opérations du cœur, comme
`test_presentation`, et la rendent en vue d'ensemble.
"""

from jidar.transcript.model import AnnotationType, EndCause, EventType
from jidar.transcript.overview import Span, ThoughtNote, overview_lines, render_overview
from jidar.transcript.presentation import render_view
from test_jidar.test_transcript.helpers import add_spoken, extension_content, make_replica


def test_every_annotation_whatever_its_visibility():
    # un silence : sa durée, puis une ligne par annotation, à son instant.
    replica = make_replica()
    replica.add_silence(23)
    replica.add_annotation(
        AnnotationType.ASIDE_REQUEST, "denis", frozenset({"denis", "alice"})
    )
    replica.extend_silence(5)
    assert render_view(replica, "charlie") == "[Silence 2,8 s]"
    assert render_overview(replica) == "[Silence 2,8 s]\n    [2,3 s : Denis demande un aparté]"


def test_annotations_of_a_silence_are_in_order():
    # dans l'ordre des frontières, et par auteur à une même frontière.
    replica = make_replica()
    replica.add_silence(4)
    everyone = replica.all_participant_ids
    replica.add_annotation(AnnotationType.HAND_RAISE, "denis", everyone)
    replica.add_annotation(AnnotationType.HAND_RAISE, "benjamin", everyone)
    replica.extend_silence(10)
    replica.add_annotation(AnnotationType.HAND_LOWER, "denis", everyone)
    assert render_overview(replica) == (
        "[Silence 1,4 s]\n"
        "    [0,4 s : Benjamin lève la main]\n"
        "    [0,4 s : Denis lève la main]\n"
        "    [1,4 s : Denis baisse la main]"
    )


def test_events_whatever_their_visibility():
    # le contenu d'un aparté, invisible des absents, y figure.
    members = frozenset({"alice", "benjamin"})
    replica = make_replica()
    replica.add_event(EventType.ASIDE_START, payload={"participants": ["alice", "benjamin"]})
    add_spoken(replica, "alice", "Un secret.", visibility=members)
    replica.add_annotation(AnnotationType.HAND_RAISE, "benjamin", members)
    replica.add_event(EventType.ASIDE_END, payload={"hands_raised": ["benjamin"]})
    assert render_overview(replica) == (
        "[Aparté : MJ Alice, Benjamin]\n[MJ Alice parle] Un secret. "
        "[Benjamin lève la main]\n[Fin d'aparté]"
    )


def test_no_skip_slot_and_no_missed_hand_change():
    # les changements de main manqués sont propres à la vue d'un absent.
    replica = make_replica()
    replica.add_event(EventType.ASIDE_START, payload={"participants": ["alice", "benjamin"]})
    replica.skip_event()
    replica.add_event(EventType.ASIDE_END, payload={"hands_raised": ["benjamin"]})
    assert render_view(replica, "charlie").endswith("[Benjamin lève la main] [Fin d'aparté]")
    assert render_overview(replica) == "[Aparté : MJ Alice, Benjamin]\n[Fin d'aparté]"
    # les pensées d'un slot SKIP restent à leur place
    thoughts = {1: [ThoughtNote("denis", 1, ("Hu", "m."))]}
    assert render_overview(replica, thoughts=thoughts) == (
        "[Aparté : MJ Alice, Benjamin]\n    [0,0 s -> 0,2 s : Denis pense] Hum.\n"
        "[Fin d'aparté]"
    )


def test_thoughts_follow_the_annotations_by_author_then_start():
    # par auteur dans l'ordre de la table (MJ Alice, Benjamin, Charlie,
    # Denis), puis par début ; « … » au bout d'une pensée pas finie.
    replica = make_replica()
    replica.add_silence(20)
    replica.add_annotation(
        AnnotationType.HAND_RAISE, "benjamin", replica.all_participant_ids
    )
    replica.extend_silence(10)
    thoughts = {0: [
        ThoughtNote("denis", 15, (" Ou", "i."), closed=False),
        ThoughtNote("charlie", 21, ("Fin",)),
        ThoughtNote("charlie", 2, (" Bo", "n. ")),
    ]}
    assert render_overview(replica, thoughts=thoughts) == (
        "[Silence 3,0 s]\n"
        "    [2,0 s : Benjamin lève la main]\n"
        "    [0,1 s -> 0,3 s : Charlie pense] Bon.\n"
        "    [2,0 s -> 2,1 s : Charlie pense] Fin\n"
        "    [1,4 s -> 1,6 s : Denis pense] Oui. …"
    )


def test_silence_of_zero_seconds():
    # rien sans annotation ni pensée ; sinon sa durée, puis ses lignes.
    replica = make_replica()
    replica.add_silence(0)
    assert render_overview(replica) == ""
    replica.add_annotation(
        AnnotationType.HAND_RAISE, "benjamin", replica.all_participant_ids
    )
    assert render_overview(replica) == "[Silence 0,0 s]\n    [0,0 s : Benjamin lève la main]"


def test_thoughts_follow_other_events_and_trail_after_the_last_one():
    replica = make_replica()
    add_spoken(replica, "charlie", "Je reste.")
    thoughts = {0: [ThoughtNote("denis", 1, ("(a)",))], 5: [ThoughtNote("denis", 1, ("(b)",))],
                3: [ThoughtNote("benjamin", 1, ("(c)",))]}
    assert render_overview(replica, thoughts=thoughts) == (
        "[Charlie parle] Je reste.\n"
        "    [0,0 s -> 0,1 s : Denis pense] (a)\n"
        "    [0,0 s -> 0,1 s : Benjamin pense] (c)\n"
        "    [0,0 s -> 0,1 s : Denis pense] (b)"
    )


# --- morceaux datés ------------------------------------------------------------


def spans(line):
    return [(s.text, s.event, s.boundary, s.strict, s.author) for s in line]


def test_a_locution_tick_by_tick_with_its_annotations_and_its_cut():
    # un tick entre dans le passé une fois diffusé : le tick k de la locution
    # quand le présent atteint la frontière k + 1 ; une annotation et la fin
    # coupée, au-delà de leur frontière.
    replica = make_replica()
    add_spoken(replica, "charlie", "Un")
    replica.add_annotation(AnnotationType.HAND_RAISE, "denis", replica.all_participant_ids)
    replica.extend_locution(*extension_content(" long.", "Un"))
    replica.end_event(EndCause.TAKE_FLOOR, "denis")
    (line,) = overview_lines(replica)
    assert "".join(s.text for s in line) == (
        "[Charlie parle] Un [Denis lève la main] long. [Denis coupe la parole]"
    )
    assert spans(line) == [
        ("[Charlie parle]", 0, 1, False, "charlie"),
        (" ", 0, 2, False, None),
        ("Un", 0, 2, False, "charlie"),
        (" ", 0, 2, True, None),
        ("[Denis lève la main]", 0, 2, True, "denis"),
        (" ", 0, 3, False, None),
        ("l", 0, 3, False, "charlie"),
        ("ong.", 0, 4, False, "charlie"),
        (" ", 0, 4, True, None),
        ("[Denis coupe la parole]", 0, 4, True, "denis"),
    ]


def test_a_thought_tick_by_tick():
    # l'en-tête de la pensée avec son premier tick, puis un morceau par tick.
    replica = make_replica()
    replica.add_silence(10)
    thoughts = {0: [ThoughtNote("denis", 3, (" Hu", "m", " bon"), closed=False)]}
    header, line = overview_lines(replica, thoughts=thoughts)
    assert spans(header) == [("[Silence 1,0 s]", 0, 1, False, None)]
    assert spans(line) == [
        ("    [0,2 s -> 0,5 s : Denis pense] ", 0, 4, False, "denis"),
        ("Hu", 0, 4, False, "denis"),
        ("m", 0, 5, False, "denis"),
        (" bon", 0, 6, False, "denis"),
        (" …", 0, 6, False, "denis"),
    ]


def test_an_annotation_of_a_silence_enters_the_past_beyond_its_frontier():
    replica = make_replica()
    replica.add_silence(4)
    replica.add_annotation(AnnotationType.HAND_RAISE, "denis", replica.all_participant_ids)
    _, line = overview_lines(replica)
    assert line == [Span("    [0,4 s : Denis lève la main]", 0, 5, True, "denis")]
