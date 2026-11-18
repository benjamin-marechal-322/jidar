"""Les pièces du moteur prises isolément : l'écrivain du transcript, les
règles des actions, les politiques et la configuration."""

import pytest

from jidar.engine import EngineConfig, LeadAnticipation, UniformArbitration
from jidar.engine.actions import (
    annotation_visibility,
    gesture_invalid_reason,
    invalid_reason,
    is_frozen,
    is_word_boundary,
    next_word_boundary,
)
from jidar.engine.signals import ApplyToSpeculative
from jidar.engine.writer import TranscriptWriter, tick_operations
from jidar.transcript import AnnotationType, EventType, Marker, Transcript
from test_jidar.test_engine.helpers import EVERYONE, GREETING, PEOPLE, Action, Op

SECRET = frozenset({"alice", "zorro"})


def writer_table():
    """Un transcript, son écrivain et les commandes émises, pour deux copies
    spéculatives : Zorro et Yoko."""
    transcript = Transcript(PEOPLE)
    commands = []
    writer = TranscriptWriter(transcript, ["zorro", "yoko"], commands.append)
    return transcript, writer, commands


def received(commands, participant_id):
    return [c.operation.kind for c in commands if c.participant_id == participant_id]


# --- l'écrivain


def test_a_new_event_is_a_skip_for_copies_that_do_not_carry_it():
    _, writer, commands = writer_table()
    writer.add_silence(3, visibility=None)
    writer.add_locution("alice", visibility=SECRET)
    assert received(commands, "zorro") == [Op.ADD_SILENCE, Op.ADD_LOCUTION]
    assert received(commands, "yoko") == [Op.ADD_SILENCE, Op.SKIP_EVENT]
    assert all(isinstance(c, ApplyToSpeculative) for c in commands)


def test_extensions_go_to_carriers_only():
    _, writer, commands = writer_table()
    writer.add_locution("alice", visibility=SECRET)
    writer.extend_locution("Psst,")
    writer.extend_locution(" viens.")
    writer.add_silence(2, visibility=SECRET)
    writer.extend_silence(1)
    assert received(commands, "zorro") == [
        Op.ADD_LOCUTION,
        Op.EXTEND_LOCUTION,
        Op.EXTEND_LOCUTION,
        Op.ADD_SILENCE,
        Op.EXTEND_SILENCE,
    ]
    assert received(commands, "yoko") == [Op.SKIP_EVENT, Op.SKIP_EVENT]


def test_annotations_go_to_those_who_see_them_and_truncations_to_all():
    _, writer, commands = writer_table()
    writer.add_silence(4, visibility=None)
    writer.add_annotation(AnnotationType.ASIDE_REQUEST, "zorro", SECRET)
    writer.truncate(Marker(0, 2))
    assert received(commands, "zorro") == [Op.ADD_SILENCE, Op.ADD_ANNOTATION, Op.TRUNCATE]
    assert received(commands, "yoko") == [Op.ADD_SILENCE, Op.TRUNCATE]


def test_a_removal_goes_to_those_who_saw_the_annotation():
    _, writer, commands = writer_table()
    writer.add_silence(4, visibility=None)
    writer.add_annotation(AnnotationType.ASIDE_REQUEST, "zorro", SECRET)
    writer.remove_annotation(AnnotationType.ASIDE_REQUEST, "zorro")
    assert received(commands, "zorro") == [
        Op.ADD_SILENCE,
        Op.ADD_ANNOTATION,
        Op.REMOVE_ANNOTATION,
    ]
    assert received(commands, "yoko") == [Op.ADD_SILENCE]


def test_a_canonical_tail_is_sent_as_is():
    transcript, writer, commands = writer_table()
    writer.add_locution("alice", visibility=None)
    writer.extend_locution("Bonjour, comment")
    writer.truncate(Marker(0, 4))
    writer.extend_locution_canonical(" comment", (2, 5, 8))
    assert transcript.event(0).text == "Bonjour, comment"
    assert commands[-1].operation.data == (" comment", (2, 5, 8))


# --- la diffusion tick par tick


def test_a_locution_is_sent_tick_by_tick_with_its_annotations():
    transcript = Transcript(PEOPLE)
    transcript.add_locution("alice", GREETING)
    transcript.add_annotation(AnnotationType.HAND_RAISE, "benjamin", EVERYONE)
    last = transcript.event(0).duration_ticks - 1
    # le tick d'ouverture ouvre la locution, chaque tick de texte la prolonge
    assert [(op.kind, op.data) for op in tick_operations(transcript, 0, 0, "zorro")] == [
        (Op.ADD_LOCUTION, ("alice", EVERYONE))
    ]
    assert [(op.kind, op.data) for op in tick_operations(transcript, 0, 1, "zorro")] == [
        (Op.EXTEND_LOCUTION, ("B", (1,)))
    ]
    assert [(op.kind, op.data) for op in tick_operations(transcript, 0, 2, "zorro")] == [
        (Op.EXTEND_LOCUTION, ("onj", (3,)))
    ]
    ending = tick_operations(transcript, 0, last, "zorro")
    assert [op.kind for op in ending] == [Op.EXTEND_LOCUTION, Op.ADD_ANNOTATION]
    assert ending[0].data == (" ?", (2,))


def test_a_silence_is_sent_one_tick_at_a_time():
    transcript = Transcript(PEOPLE)
    transcript.add_silence(3)
    assert [op.data for op in tick_operations(transcript, 0, 0, "zorro")] == [(0, EVERYONE)]
    assert [(op.kind, op.data) for op in tick_operations(transcript, 0, 2, "zorro")] == [
        (Op.EXTEND_SILENCE, (1,))
    ]


def test_an_invisible_event_is_a_skip_sent_with_its_first_tick():
    transcript = Transcript(PEOPLE)
    transcript.add_locution("alice", "Psst, viens.", visibility=SECRET)
    assert [op.kind for op in tick_operations(transcript, 0, 0, "yoko")] == [Op.SKIP_EVENT]
    assert tick_operations(transcript, 0, 1, "yoko") == []


def test_invisible_annotations_are_not_sent():
    transcript = Transcript(PEOPLE)
    transcript.add_silence(2)
    transcript.add_annotation(AnnotationType.ASIDE_REQUEST, "zorro", SECRET)
    assert [op.kind for op in tick_operations(transcript, 0, 2, "zorro")] == [
        Op.EXTEND_SILENCE,
        Op.ADD_ANNOTATION,
    ]
    assert [op.kind for op in tick_operations(transcript, 0, 2, "yoko")] == [Op.EXTEND_SILENCE]


# --- les règles des actions


def greeting_table():
    transcript = Transcript(PEOPLE)
    transcript.add_locution("alice", GREETING)
    return transcript, transcript.event(0)


def test_word_boundaries():
    _, locution = greeting_table()
    # le début du texte, après le tick d'ouverture, en est une
    assert [b for b in range(1, 12) if is_word_boundary(locution, b)] == [1, 4, 7, 10, 11]
    assert next_word_boundary(locution, 2) == 4
    assert next_word_boundary(locution, 4) == 4
    assert next_word_boundary(locution, 8) == 10


def test_floor_actions_depend_on_who_speaks():
    transcript, _ = greeting_table()
    marker = Marker(0, 4)
    assert invalid_reason(transcript, "alice", Action.TAKE_FLOOR, marker) is not None
    assert invalid_reason(transcript, "zorro", Action.TAKE_FLOOR, marker) is None
    assert invalid_reason(transcript, "alice", Action.START_SILENCE, marker) is None
    assert invalid_reason(transcript, "zorro", Action.START_SILENCE, marker) is not None
    # la fin naturelle d'une locution LLM est son dernier segment, pas une action
    assert invalid_reason(transcript, "alice", Action.STOP_SPEAKING, marker) is not None
    # une coupure peut tomber au milieu d'un mot, pas une insertion
    assert invalid_reason(transcript, "alice", Action.START_SILENCE, Marker(0, 3)) is None
    assert invalid_reason(transcript, "zorro", Action.TAKE_FLOOR, Marker(0, 3)) is None
    assert invalid_reason(transcript, "zorro", Action.RAISE_HAND, Marker(0, 3)) is not None


def test_hand_actions_follow_the_hand_state():
    transcript = Transcript(PEOPLE)
    transcript.add_silence(4)
    assert invalid_reason(transcript, "zorro", Action.LOWER_HAND, Marker(0, 3)) is not None
    transcript.delete_after(Marker(0, 3))
    transcript.add_annotation(AnnotationType.HAND_RAISE, "zorro", EVERYONE)
    transcript.extend_silence(2)
    assert invalid_reason(transcript, "zorro", Action.RAISE_HAND, Marker(0, 5)) is not None
    assert invalid_reason(transcript, "zorro", Action.LOWER_HAND, Marker(0, 5)) is None
    # l'état considéré est celui du marqueur : avant la main levée
    assert invalid_reason(transcript, "zorro", Action.RAISE_HAND, Marker(0, 2)) is None


def test_aside_requests_are_for_players_one_at_a_time():
    transcript = Transcript(PEOPLE)
    transcript.add_silence(2)
    marker = Marker(0, 3)
    assert invalid_reason(transcript, "alice", Action.REQUEST_ASIDE, marker) is not None
    assert invalid_reason(transcript, "zorro", Action.CANCEL_ASIDE_REQUEST, marker) is not None
    transcript.add_annotation(AnnotationType.ASIDE_REQUEST, "zorro", SECRET)
    assert invalid_reason(transcript, "zorro", Action.REQUEST_ASIDE, marker) is not None
    assert invalid_reason(transcript, "zorro", Action.CANCEL_ASIDE_REQUEST, marker) is None


def test_actions_need_a_locution_or_a_silence():
    transcript = Transcript(PEOPLE)
    assert invalid_reason(transcript, "zorro", Action.TAKE_FLOOR, Marker(-1, 0)) is not None
    transcript.add_event(EventType.ASIDE_START, payload={"participants": ["alice"]})
    assert invalid_reason(transcript, "zorro", Action.TAKE_FLOOR, Marker(0, 1)) is not None


def test_aside_actions_are_for_the_game_master_and_follow_the_aside_state():
    transcript, _ = greeting_table()
    start = {"participants": ["alice", "zorro"]}
    mid_word = Marker(0, 3)
    # une coupure : permise au milieu d'un mot, au MJ seulement
    assert invalid_reason(transcript, "alice", Action.ASIDE_START, mid_word, start) is None
    assert invalid_reason(transcript, "zorro", Action.ASIDE_START, mid_word, start)
    assert invalid_reason(transcript, "alice", Action.ASIDE_START, mid_word, {})
    assert invalid_reason(transcript, "alice", Action.ASIDE_END, mid_word)
    assert invalid_reason(transcript, "alice", Action.ASIDE_ADD, mid_word, {"participant": "yoko"})
    # dans un aparté en cours
    transcript.add_event(EventType.ASIDE_START, payload=start)
    transcript.add_silence(2, visibility=SECRET)
    inside = Marker(2, 2)

    def reason(action, payload=None):
        return invalid_reason(transcript, "alice", action, inside, payload)

    assert reason(Action.ASIDE_START, start)
    assert reason(Action.ASIDE_ADD, {"participant": "yoko"}) is None
    assert reason(Action.ASIDE_ADD, {"participant": "zorro"})
    assert reason(Action.ASIDE_REMOVE, {"participant": "alice"})
    assert reason(Action.ASIDE_END) is None


def test_gestures_are_validated_against_the_declared_state():
    transcript = Transcript(PEOPLE)
    transcript.add_silence(4)
    raised = frozenset({AnnotationType.HAND_RAISE})
    requested = frozenset({AnnotationType.ASIDE_REQUEST})
    # le transcript n'a encore rien inscrit : seul l'état déclaré compte
    assert gesture_invalid_reason(transcript, "benjamin", Action.RAISE_HAND, raised)
    assert gesture_invalid_reason(transcript, "benjamin", Action.LOWER_HAND, raised) is None
    assert gesture_invalid_reason(transcript, "benjamin", Action.LOWER_HAND, frozenset())
    assert gesture_invalid_reason(transcript, "benjamin", Action.REQUEST_ASIDE, requested)
    assert gesture_invalid_reason(transcript, "alice", Action.REQUEST_ASIDE, frozenset())
    assert gesture_invalid_reason(transcript, "benjamin", Action.CANCEL_ASIDE_REQUEST, frozenset())


def test_absents_of_an_aside_are_frozen():
    transcript = Transcript(PEOPLE)
    transcript.add_event(EventType.ASIDE_START, payload={"participants": ["alice", "zorro"]})
    transcript.add_silence(2, visibility=SECRET)
    marker = Marker(1, 2)
    assert is_frozen(transcript, "yoko", marker)
    assert not is_frozen(transcript, "zorro", marker)
    assert invalid_reason(transcript, "yoko", Action.RAISE_HAND, marker) is not None


def test_annotation_visibility():
    transcript, locution = greeting_table()
    hand, request = AnnotationType.HAND_RAISE, AnnotationType.ASIDE_REQUEST
    assert annotation_visibility(transcript, "zorro", hand, locution) == EVERYONE
    assert annotation_visibility(transcript, "zorro", request, locution) == SECRET


# --- les politiques et la configuration


def test_lead_anticipation():
    with pytest.raises(ValueError):
        LeadAnticipation(0)
    transcript = Transcript(PEOPLE)
    transcript.add_silence(10)
    transcript.commit_to(Marker(0, 3))
    policy = LeadAnticipation(5)
    assert policy.should_produce(transcript, Marker(0, 7))
    assert not policy.should_produce(transcript, Marker(0, 8))


def test_uniform_arbitration_is_reproducible_and_order_free():
    transcript = Transcript(PEOPLE)
    draws = [UniformArbitration(seed).choose(["zorro", "yoko"], transcript) for seed in range(8)]
    again = [UniformArbitration(seed).choose(["yoko", "zorro"], transcript) for seed in range(8)]
    assert draws == again
    assert set(draws) == {"zorro", "yoko"}


def test_engine_config_validation():
    with pytest.raises(ValueError):
        EngineConfig(silence_block=0, lot_size=5)
    with pytest.raises(ValueError):
        EngineConfig(silence_block=10, lot_size=0)
    with pytest.raises(ValueError):
        EngineConfig(silence_block=10, lot_size=3)
    assert EngineConfig(silence_block=12, lot_size=4).silence_block == 12
