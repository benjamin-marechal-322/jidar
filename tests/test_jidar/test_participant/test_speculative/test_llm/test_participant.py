"""Le participant LLM sur le double déterministe du service (conception 7.4)."""

import random
import threading

import pytest

from jidar.inference import FakeInferenceService
from jidar.participant.operation import ReplicaOperation, ReplicaOperationKind
from jidar.participant.speculative import Interruption, InterruptionKind, RequestCancelled
from jidar.participant.speculative.implementations.llm.actions import (
    LlmAction,
    possible_actions,
)
from jidar.participant.speculative.implementations.llm.participant import (
    LlmParticipant,
    corrected,
)
from jidar.participant.speculative.implementations.llm.sheet import ModelSheet
from jidar.transcript import AnnotationType, EndCause, Marker

from .helpers import make_participants, say

Kind = ReplicaOperationKind


@pytest.fixture
def sheet(tmp_path):
    consignes = tmp_path / "consignes.md"
    consignes.write_text("En-tête\n\n---\n\n## Tronc\n\nConsignes.\n", encoding="utf-8")
    return ModelSheet(
        model="faux", template_options={}, consignes=consignes,
        player_sections=("Tronc",), game_master_sections=("Tronc",), segment_tokens=4,
    )


def make(sheet, scorer=None, generator=None, seed=0):
    kwargs = {"scorer": scorer or (lambda text, candidates: {"1": 1.0})}
    if generator:
        kwargs["generator"] = generator
    service = FakeInferenceService(**kwargs)
    participant = LlmParticipant(
        "zorro", make_participants(), service, sheet, "Profil.", rng=random.Random(seed)
    )
    return service, participant


def feed(participant, kind, *data):
    participant.apply(ReplicaOperation(kind, data))


def silence(participant, ticks):
    feed(participant, Kind.ADD_SILENCE, ticks, frozenset({"alice", "benjamin", "zorro"}))


def before_question(text):
    """La dernière ligne du transcript d'une question `<agir>`."""
    return text.split("\n<agir>")[0].rsplit("\n", 1)[-1]


def choose(rules):
    """Un évaluateur : le numéro choisi selon la dernière ligne du transcript
    (égale à l'une des lignes données), « 1 » sinon."""
    def scorer(text, candidates):
        line = before_question(text)
        answer = next((n for expected, n in rules if expected == line), "1")
        return {answer: 1.0}
    return scorer


# --- tirage -----------------------------------------------------------------


def test_correction_renormalizes_then_raises_nothing_to_the_exponent():
    raw = {LlmAction.NOTHING: 0.25, LlmAction.TAKE_FLOOR: 0.15, LlmAction.RAISE_HAND: 0.1}
    same = corrected(raw, 1.0)
    assert same[LlmAction.NOTHING] == pytest.approx(0.5)
    assert same[LlmAction.TAKE_FLOOR] == pytest.approx(0.3)
    squared = corrected(raw, 2.0)
    assert squared[LlmAction.NOTHING] == pytest.approx(0.25)
    assert squared[LlmAction.TAKE_FLOOR] == pytest.approx(0.75 * 0.6)
    assert squared[LlmAction.RAISE_HAND] == pytest.approx(0.75 * 0.4)
    assert corrected({LlmAction.NOTHING: 0.0}, 2.0) == {LlmAction.NOTHING: 1.0}


def test_possible_actions_follow_the_moment(sheet):
    _, participant = make(sheet)
    replica = participant.replica
    say(replica, "alice", "Bonjour à tous")
    event = replica.event(0)
    mid_word = next(b for b in range(1, event.duration_ticks)
                    if event.text[event.cuts[b - 1]] != " ")
    assert possible_actions(replica, "zorro", Marker(0, mid_word), False) == [
        LlmAction.NOTHING, LlmAction.TAKE_FLOOR,
    ]
    assert possible_actions(replica, "zorro", Marker(0, event.duration_ticks), False) == [
        LlmAction.NOTHING, LlmAction.TAKE_FLOOR, LlmAction.RAISE_HAND, LlmAction.REQUEST_ASIDE,
    ]
    replica.end_event(EndCause.STOP_SPEAKING, "alice")
    replica.add_silence(5)
    assert possible_actions(replica, "zorro", Marker(1, 3), True) == [
        LlmAction.NOTHING, LlmAction.TAKE_FLOOR, LlmAction.RAISE_HAND,
        LlmAction.STOP_THINKING, LlmAction.REQUEST_ASIDE,
    ]


# --- demande d'action ---------------------------------------------------------


def test_a_lot_without_action_is_one_grouped_request(sheet):
    service, participant = make(sheet)
    silence(participant, 10)
    assert participant.ask(0, 2, 6) == []
    (call,) = service.calls
    assert call.kind == "score"
    assert call.deadline == (0, 2)
    assert [before_question(t) for t in call.texts] == [
        "[Silence 0.3 s]", "[Silence 0.4 s]", "[Silence 0.5 s]", "[Silence 0.6 s]",
    ]
    assert "à cet instant (silence depuis 0,3 s) :\n1. Ne rien faire\n2. Prendre la parole" in (
        call.texts[0]
    )


def test_the_first_action_drawn_ends_the_lot(sheet):
    service, participant = make(sheet, scorer=choose([("[Silence 0.4 s]", "2")]))
    silence(participant, 10)
    assert participant.ask(0, 0, 8) == [Interruption(4, InterruptionKind.TAKE_FLOOR)]


def test_numbers_outside_the_list_are_ignored(sheet):
    service, participant = make(sheet, scorer=lambda text, c: {"9": 0.9, "1": 0.1})
    silence(participant, 10)
    assert participant.ask(0, 0, 5) == []


# --- pensée -------------------------------------------------------------------


def words(n):
    return "".join(f" m{i}" for i in range(n))


def test_thinking_starts_inside_the_lot_and_is_never_sent(sheet):
    service, participant = make(
        sheet, scorer=choose([("[Silence 0.2 s]", "4")]),
        generator=lambda text: (words(20), False),
    )
    silence(participant, 20)
    assert participant.ask(0, 0, 5) == []
    (thought,) = participant.thoughts
    assert (thought.start, len(thought.tokens), thought.closed) == (2, 3, False)
    kinds = [c.kind for c in service.calls]
    assert kinds == ["score", "generate", "score"]
    assert all(c.deadline == (0, 0) for c in service.calls)
    regenerated = service.calls[2].texts
    assert [before_question(t) for t in regenerated] == [
        "[Zorro - pensée] m0", "[Zorro - pensée] m0 m1", "[Zorro - pensée] m0 m1 m2",
    ]
    assert "Arrêter de réfléchir" in regenerated[0]
    assert service.calls[1].texts[0].endswith("[Zorro - pensée]")


def test_a_thought_goes_on_one_token_per_tick_in_the_next_lots(sheet):
    service, participant = make(
        sheet, scorer=choose([("[Silence 0.2 s]", "4")]),
        generator=lambda text: (words(20), False),
    )
    silence(participant, 20)
    participant.ask(0, 0, 5)
    participant.ask(0, 5, 9)
    (thought,) = participant.thoughts
    assert len(thought.tokens) == 7
    assert service.calls[-2].kind == "generate"
    assert service.calls[-2].texts[0].endswith("[Zorro - pensée] m0 m1 m2")


def test_stopping_a_thought_drops_its_later_tokens(sheet):
    service, participant = make(
        sheet, scorer=choose([("[Silence 0.2 s]", "4"), ("[Zorro - pensée] m0 m1", "4")]),
        generator=lambda text: (words(20), False),
    )
    silence(participant, 20)
    assert participant.ask(0, 0, 8) == []
    (thought,) = participant.thoughts
    assert (len(thought.tokens), thought.closed) == (2, True)
    last = service.calls[-1].texts
    assert before_question(last[0]) == "[Zorro - pensée] m0 m1 [Silence 0.1 s]"


def test_a_thought_ends_with_the_end_of_turn(sheet):
    service, participant = make(
        sheet, scorer=choose([("[Silence 0.2 s]", "4")]),
        generator=lambda text: (" court", True),
    )
    silence(participant, 20)
    assert participant.ask(0, 0, 6) == []
    (thought,) = participant.thoughts
    assert (len(thought.tokens), thought.closed) == (1, True)
    assert before_question(service.calls[-1].texts[-1]) == (
        "[Zorro - pensée] court [Silence 0.3 s]"
    )


def test_truncation_folds_the_thoughts(sheet):
    service, participant = make(
        sheet, scorer=choose([("[Silence 0.2 s]", "4")]),
        generator=lambda text: (words(20), False),
    )
    silence(participant, 20)
    participant.ask(0, 0, 8)
    feed(participant, Kind.TRUNCATE, Marker(0, 5))
    (thought,) = participant.thoughts
    assert (len(thought.tokens), thought.closed) == (3, False)
    # une action d'un autre à la frontière où la pensée commence : elle reste,
    # vide et en cours
    feed(participant, Kind.TRUNCATE, Marker(0, 2))
    (thought,) = participant.thoughts
    assert (thought.tokens, thought.closed) == ([], False)
    feed(participant, Kind.TRUNCATE, Marker(0, 1))
    assert participant.thoughts == []


# --- génération ---------------------------------------------------------------


def test_a_final_segment_opens_the_locution(sheet):
    service, participant = make(sheet, generator=lambda text: (" Bonjour à tous.", True))
    silence(participant, 10)
    segment = participant.generate()
    assert (segment.text, segment.final) == ("Bonjour à tous.", True)
    (call,) = service.calls
    assert call.deadline == (0, 10)
    assert call.texts[0].endswith("[Silence 1.0 s]\n[Zorro parle] <ta parole>\n<parler> Zorro"
                                  "\n</utilisateur><reponse>\n[Silence 1.0 s]\n[Zorro parle]")


def test_a_segment_is_cut_at_the_last_word_end(sheet):
    service, participant = make(sheet, generator=lambda text: (" un deux trois quatre cinq", True))
    silence(participant, 10)
    segment = participant.generate()
    assert (segment.text, segment.final) == ("un deux trois", False)


def test_a_continuation_starts_with_a_space(sheet):
    service, participant = make(sheet, generator=lambda text: (" et voilà.", True))
    feed(participant, Kind.ADD_LOCUTION, "zorro", "Bonjour", (3, 7),
         frozenset({"alice", "benjamin", "zorro"}))
    segment = participant.generate()
    assert (segment.text, segment.final) == (" et voilà.", True)
    assert service.calls[0].texts[0].endswith("<reponse>\n[Zorro parle] Bonjour")


def test_an_empty_answer_ends_the_locution(sheet):
    service, participant = make(sheet, generator=lambda text: ("", True))
    silence(participant, 3)
    segment = participant.generate()
    assert (segment.text, segment.final) == ("", True)


# --- annulation ---------------------------------------------------------------


def test_cancel_interrupts_the_call_in_progress(sheet):
    service, participant = make(sheet)
    silence(participant, 10)
    service.gate.clear()
    outcome = []

    def call():
        try:
            outcome.append(participant.ask(0, 0, 5, request_id=7))
        except RequestCancelled:
            outcome.append("annulé")

    thread = threading.Thread(target=call)
    thread.start()
    assert service.waiting.wait(2)
    participant.cancel(6)  # une autre demande : l'appel en cours continue
    assert thread.is_alive()
    participant.cancel(7)
    thread.join(2)
    assert outcome == ["annulé"]
    service.gate.set()
    assert participant.ask(0, 0, 5, request_id=8) == []


def test_a_request_cancelled_before_its_call_fails_at_once(sheet):
    """L'annulation arrivée entre le début de la demande dans le pilote et la
    création de son jeton n'est pas perdue."""
    service, participant = make(sheet)
    silence(participant, 10)
    participant.cancel(4)
    with pytest.raises(RequestCancelled):
        participant.ask(0, 0, 3, request_id=4)
    assert service.calls == []


def test_a_stale_cancellation_is_forgotten(sheet):
    """L'annulation d'une demande déjà finie n'atteint pas les suivantes."""
    service, participant = make(sheet)
    silence(participant, 10)
    assert participant.ask(0, 0, 3, request_id=4) == []
    participant.cancel(4)
    assert participant.ask(0, 3, 6, request_id=5) == []
    assert participant.ask(0, 6, 9) == []


def test_a_non_breaking_space_does_not_end_a_word(sheet):
    service, participant = make(sheet, generator=lambda text: (" Oui, bien sûr !", False))
    silence(participant, 10)
    segment = participant.generate()
    assert (segment.text, segment.final) == ("Oui, bien", False)


def test_blank_generations_are_retried_longer_before_giving_up(sheet):
    service, participant = make(sheet, generator=lambda text: ("   ", False))
    silence(participant, 10)
    segment = participant.generate()
    assert (segment.text, segment.final) == ("", True)
    assert [c.kind for c in service.calls] == ["generate"] * 4


def test_a_replaced_event_is_rendered_anew(sheet):
    """Un événement remplacé par un autre de même forme (même durée, même fin)
    n'est pas confondu avec lui."""
    service, participant = make(sheet, generator=lambda text: ("", True))
    everyone = frozenset({"alice", "benjamin", "zorro"})
    feed(participant, Kind.ADD_LOCUTION, "alice", "Oui.", (4,), everyone)
    feed(participant, Kind.END_EVENT, EndCause.STOP_SPEAKING, "alice")
    first = service.detokenize(participant.speech_prompt())
    assert "[MJ Alice parle] Oui." in first
    feed(participant, Kind.TRUNCATE, Marker(0, 0))
    feed(participant, Kind.ADD_LOCUTION, "alice", "Non.", (4,), everyone)
    feed(participant, Kind.END_EVENT, EndCause.STOP_SPEAKING, "alice")
    second = service.detokenize(participant.speech_prompt())
    assert "[MJ Alice parle] Non." in second and "Oui." not in second


def test_speech_cannot_glue_onto_the_last_word(sheet):
    """« J'aime le chat » ne peut pas devenir « J'aime le chaton » : la parole
    générée commence par une espace (la contrainte du double la vérifie)."""
    service, participant = make(sheet, generator=lambda text: ("on du voisin.", True))
    feed(participant, Kind.ADD_LOCUTION, "zorro", "J'aime le chat", (1, 6, 9, 14),
         frozenset({"alice", "benjamin", "zorro"}))
    with pytest.raises(ValueError, match="hors contrainte"):
        participant.generate()
    service.generator = lambda text: (" du voisin.", True)
    assert participant.generate().text == " du voisin."


def test_a_thought_may_resume_inside_a_word(sheet):
    service, participant = make(
        sheet, scorer=choose([("[Silence 0.2 s]", "4")]),
        generator=lambda text: ("ton m1 m2 m3 m4 m5", False),
    )
    silence(participant, 20)
    assert participant.ask(0, 0, 5) == []
    (thought,) = participant.thoughts
    assert len(thought.tokens) == 3


def test_a_continuation_has_a_single_leading_space(sheet):
    service, participant = make(sheet, generator=lambda text: ("   et voilà.", True))
    feed(participant, Kind.ADD_LOCUTION, "zorro", "Bonjour", (3, 7),
         frozenset({"alice", "benjamin", "zorro"}))
    assert participant.generate().text == " et voilà."


def test_the_state_says_who_just_started_and_who_cut_me(sheet):
    from jidar.participant.speculative.implementations.llm.actions import situation

    _, participant = make(sheet)
    replica = participant.replica
    say(replica, "zorro", "Je vais vous dire une chose")
    replica.end_event(EndCause.TAKE_FLOOR, "alice")
    say(replica, "alice", "Attends un peu, Zorro, laisse-moi finir")
    event = replica.event(1)
    early = next(b for b in range(1, event.duration_ticks + 1)
                 if event.text[: event.cuts[b - 1]].strip() == "Attends")
    assert situation(replica, "zorro", Marker(1, early), False).startswith(
        "MJ Alice vient de commencer à parler et vient de te couper la parole")
    late = event.duration_ticks
    assert situation(replica, "zorro", Marker(1, late), False) == (
        "MJ Alice est en train de parler et vient de te couper la parole")
    assert situation(replica, "benjamin", Marker(1, late), False) == (
        "MJ Alice est en train de parler")


def test_the_decision_journal_receives_each_decision_with_its_prompt(sheet):
    service, participant = make(sheet, scorer=choose([("[Silence 0.2 s]", "2")]))
    records = []
    participant.decision_journal = records.append
    silence(participant, 3)
    participant.ask(0, 0, 3)
    assert [(r["boundary"], r["action"]) for r in records] == [(1, "rien"), (2, "parole")]
    assert records[1]["raw"]["parole"] == 1.0
    text = service.detokenize(records[1]["prompt"])
    assert "[Silence 0.2 s]\n<agir> Zorro, à cet instant (silence depuis 0,2 s) :" in text


def test_the_own_hand_can_be_said_in_the_present_state(sheet):
    service, participant = make(sheet)
    silence(participant, 2)
    feed(participant, Kind.ADD_ANNOTATION, AnnotationType.HAND_RAISE, "zorro",
         frozenset({"alice", "benjamin", "zorro"}), None, {})
    feed(participant, Kind.EXTEND_SILENCE, 3)
    tokens, _ = participant._question(0, 5)
    assert "ta main est levée" not in service.detokenize(tokens)
    participant.own_hand_in_situation = True
    tokens, _ = participant._question(0, 5)
    assert "(silence depuis 0,5 s, ta main est levée)" in service.detokenize(tokens)
