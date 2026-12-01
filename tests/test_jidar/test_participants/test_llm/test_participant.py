"""Le participant LLM sur le double déterministe du service (conception 7.4)."""

import dataclasses
import random
import re
import threading

import pytest

from jidar.inference import Cancelled, FakeInferenceService, Generation
from jidar.participants.llm.actions import EXPONENT_KEYS, LlmAction, label, possible_actions
from jidar.participants.llm.participant import LlmParticipant, corrected
from jidar.participants.llm.sheet import ModelSheet
from jidar.protocol import (
    Action,
    Interruption,
    ReplicaOperation,
    ReplicaOperationKind,
    RequestCancelled,
)
from jidar.transcript import AnnotationType, EndCause, EventType, Marker
from test_jidar.test_transcript.helpers import locution_content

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


def take_floor(participant, speaker="zorro"):
    """Ce que le moteur envoie quand un participant prend la parole dans le
    silence en cours : la fin du silence, puis sa locution, ouverte et vide."""
    feed(participant, Kind.END_EVENT, EndCause.TAKE_FLOOR, speaker)
    feed(participant, Kind.ADD_LOCUTION, speaker, frozenset({"alice", "benjamin", "zorro"}))


def open_with(participant, speaker, text, cuts):
    """La locution d'un participant, ouverte puis prolongée de son texte."""
    feed(participant, Kind.ADD_LOCUTION, speaker, frozenset({"alice", "benjamin", "zorro"}))
    feed(participant, Kind.EXTEND_LOCUTION, text, cuts)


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


def test_correction_keeps_the_probabilities_and_corrects_each_action():
    """Spec III.2 : p'(a) = 1 − (1 − p(a))^k_a sur les probabilités du
    modèle telles quelles, « ne rien faire » prenant le reste — la masse des
    tokens non attendus comprise (ici 0,5)."""
    raw = {LlmAction.NOTHING: 0.25, LlmAction.TAKE_FLOOR: 0.15, LlmAction.RAISE_HAND: 0.1}
    same = corrected(raw, {})
    assert same[LlmAction.NOTHING] == pytest.approx(0.75)
    assert same[LlmAction.TAKE_FLOOR] == pytest.approx(0.15)
    slowed = corrected(raw, {LlmAction.TAKE_FLOOR: 0.5, LlmAction.RAISE_HAND: 1.0})
    assert slowed[LlmAction.TAKE_FLOOR] == pytest.approx(1 - 0.85 ** 0.5)
    assert slowed[LlmAction.RAISE_HAND] == pytest.approx(0.1)
    assert slowed[LlmAction.NOTHING] == pytest.approx(1 - (1 - 0.85 ** 0.5) - 0.1)
    assert list(slowed)[0] is LlmAction.NOTHING
    assert corrected({LlmAction.NOTHING: 0.0}, {}) == {LlmAction.NOTHING: 1.0}


def test_a_misunderstood_question_leans_to_doing_nothing():
    """Le modèle ne répond presque pas par un numéro (masse 0,02) : sans
    renormalisation, sa préférence pour couper ne pèse que 0,02 — il ne fait
    rien (Benjamin, 30 novembre 2026)."""
    raw = {LlmAction.NOTHING: 0.001, LlmAction.TAKE_FLOOR: 0.019}
    distribution = corrected(raw, {})
    assert distribution[LlmAction.TAKE_FLOOR] == pytest.approx(0.019)
    assert distribution[LlmAction.NOTHING] == pytest.approx(0.981)


def test_taking_the_floor_has_its_exponent_in_a_silence_and_another_to_cut(sheet):
    """L'exposant de « prendre la parole » est celui de sa situation : dans
    un silence, ou en coupant quelqu'un."""
    exponents = dict.fromkeys(EXPONENT_KEYS, 1.0) | {"parole_silence": 0.5, "parole_coupe": 0.1}
    _, participant = make(dataclasses.replace(sheet, exponents=exponents))
    say(participant.replica, "alice", "Bonjour à tous")
    raw = {LlmAction.NOTHING: 0.5, LlmAction.TAKE_FLOOR: 0.5}
    assert participant.correct(0, 3, raw)[LlmAction.TAKE_FLOOR] == pytest.approx(1 - 0.5 ** 0.1)
    participant.replica.end_event(EndCause.STOP_SPEAKING, "alice")
    participant.replica.add_silence(5)
    assert participant.correct(1, 3, raw)[LlmAction.TAKE_FLOOR] == pytest.approx(1 - 0.5 ** 0.5)


def test_a_hand_gesture_while_speaking_has_its_label_and_the_same_exponent(sheet):
    """Lever la main pendant sa propre réplique a son libellé
    (`lever_main_parle`), mais l'exposant de lever la main (Benjamin, 1er
    décembre)."""
    exponents = dict.fromkeys(EXPONENT_KEYS, 1.0) | {"lever_main": 0.1}
    _, participant = make(dataclasses.replace(sheet, exponents=exponents))
    replica = participant.replica
    raw = {LlmAction.NOTHING: 0.5, LlmAction.RAISE_HAND: 0.5}
    say(replica, "zorro", "Je regarde la porte")
    mine = Marker(0, replica.event(0).duration_ticks)
    assert label(LlmAction.RAISE_HAND, replica, "zorro", mine, False, sheet.labels) == \
        "Lever la main (tu as déjà la parole)"
    assert participant.correct(0, mine.boundary, raw)[LlmAction.RAISE_HAND] == pytest.approx(
        1 - 0.5 ** 0.1)
    replica.end_event(EndCause.STOP_SPEAKING, "zorro")
    say(replica, "alice", "Bonjour à tous")
    other = Marker(1, replica.event(1).duration_ticks)
    assert label(LlmAction.RAISE_HAND, replica, "zorro", other, False, sheet.labels) == \
        "Lever la main"
    assert participant.correct(1, other.boundary, raw)[LlmAction.RAISE_HAND] == pytest.approx(
        1 - 0.5 ** 0.1)


def test_possible_actions_follow_the_moment(sheet):
    _, participant = make(sheet)
    replica = participant.replica
    say(replica, "alice", "Bonjour à tous")
    event = replica.event(0)
    mid_word = next(b for b in range(2, event.duration_ticks)
                    if event.text[event.cuts[b - 1]] != " ")
    assert possible_actions(replica, "zorro", Marker(0, mid_word), False) == [
        LlmAction.NOTHING, LlmAction.TAKE_FLOOR,
    ]
    assert possible_actions(replica, "zorro", Marker(0, event.duration_ticks), False) == [
        LlmAction.NOTHING, LlmAction.TAKE_FLOOR, LlmAction.RAISE_HAND, LlmAction.REQUEST_ASIDE,
    ]
    replica.end_event(EndCause.STOP_SPEAKING, "alice")
    replica.add_silence(5)
    assert possible_actions(replica, "zorro", Marker(1, 4), True) == [
        LlmAction.NOTHING, LlmAction.TAKE_FLOOR, LlmAction.RAISE_HAND,
        LlmAction.STOP_THINKING, LlmAction.REQUEST_ASIDE,
    ]
    # au milieu d'un mot de sa pensée : pas d'action discrète
    assert possible_actions(replica, "zorro", Marker(1, 4), True, inside_word=True) == [
        LlmAction.NOTHING, LlmAction.TAKE_FLOOR, LlmAction.STOP_THINKING,
    ]


# --- demande d'action ---------------------------------------------------------


def test_a_lot_without_action_is_one_grouped_request(sheet):
    service, participant = make(sheet)
    silence(participant, 10)
    assert participant.ask(0, 3, 7) == []
    (call,) = service.calls
    assert call.kind == "score"
    assert call.deadline == (0, 3)
    assert [before_question(t) for t in call.texts] == [
        "[Silence 0,3 s]", "[Silence 0,4 s]", "[Silence 0,5 s]", "[Silence 0,6 s]",
    ]
    assert "à cet instant (silence depuis 0,3 s) :\n1. Ne rien faire\n2. Prendre la parole" in (
        call.texts[0]
    )


def test_the_first_action_drawn_ends_the_lot(sheet):
    service, participant = make(sheet, scorer=choose([("[Silence 0,4 s]", "2")]))
    silence(participant, 10)
    assert participant.ask(0, 1, 9) == [Interruption(5, Action.TAKE_FLOOR)]


def test_numbers_outside_the_list_are_ignored(sheet):
    service, participant = make(sheet, scorer=lambda text, c: {"9": 0.9, "1": 0.1})
    silence(participant, 10)
    assert participant.ask(0, 1, 6) == []


# --- pensée -------------------------------------------------------------------


#: Une contrainte qui admet le saut de ligne (sans crochets).
WITH_NEWLINE = r"[^\[\]]*"


def words(n):
    return "".join(f" m{i}" for i in range(n))


def test_thinking_starts_inside_the_lot_and_is_never_sent(sheet):
    service, participant = make(
        sheet, scorer=choose([("[Silence 0,2 s]", "4")]),
        generator=lambda text: (words(20), False),
    )
    silence(participant, 20)
    assert participant.ask(0, 1, 6) == []
    (thought,) = participant.thoughts
    assert (thought.start, len(thought.tokens), thought.closed) == (3, 3, False)
    kinds = [c.kind for c in service.calls]
    assert kinds == ["score", "generate", "score"]
    assert all(c.deadline == (0, 1) for c in service.calls)
    regenerated = service.calls[2].texts
    assert [before_question(t) for t in regenerated] == [
        "[Zorro - pensée] m0", "[Zorro - pensée] m0 m1", "[Zorro - pensée] m0 m1 m2",
    ]
    assert "Arrêter de réfléchir" in regenerated[0]
    assert service.calls[1].texts[0].endswith("[Zorro - pensée]")


def test_a_thought_goes_on_one_token_per_tick_in_the_next_lots(sheet):
    service, participant = make(
        sheet, scorer=choose([("[Silence 0,2 s]", "4")]),
        generator=lambda text: (words(20), False),
    )
    silence(participant, 20)
    participant.ask(0, 1, 6)
    participant.ask(0, 6, 10)
    (thought,) = participant.thoughts
    assert len(thought.tokens) == 7
    # la génération continue la première : son prompt, suivi de tous les
    # tokens générés depuis, la réserve (« m3 ») comprise
    first, second = [c.texts[0] for c in service.calls if c.kind == "generate"]
    assert first.endswith("[Zorro - pensée]")
    assert second == first + " m0 m1 m2 m3"


def test_restored_thoughts_go_on_where_they_were(sheet):
    """Une pensée reprise d'une sauvegarde (conception 4.7) : retokenisée tick
    par tick, elle se prolonge d'un flux nouveau qui part de son texte."""
    service, participant = make(sheet, generator=lambda text: (words(20), False))
    participant.restore_thoughts([(0, 3, [" m0", " m1"], False), (0, 1, [" a"], True)])
    # la copie se construit ensuite, de l'histoire envoyée à la reprise : une
    # annotation au milieu d'une pensée ne la replie pas
    silence(participant, 3)
    feed(participant, Kind.ADD_ANNOTATION, AnnotationType.HAND_RAISE, "alice",
         frozenset({"alice", "benjamin", "zorro"}), None, {})
    feed(participant, Kind.EXTEND_SILENCE, 17)
    first, thought = participant.thoughts
    assert (first.start, first.closed) == (1, True)
    assert (thought.start, thought.stop, thought.closed) == (3, 5, False)
    participant.ask(0, 5, 8)
    (call,) = [c for c in service.calls if c.kind == "generate"]
    assert call.texts[0].endswith("[Zorro - pensée] m0 m1")
    assert thought.stop >= 8
    with pytest.raises(RuntimeError):
        participant.restore_thoughts([])


def test_stopping_a_thought_drops_its_later_tokens(sheet):
    service, participant = make(
        sheet, scorer=choose([("[Silence 0,2 s]", "4"), ("[Zorro - pensée] m0 m1", "4")]),
        generator=lambda text: (words(20), False),
    )
    silence(participant, 20)
    assert participant.ask(0, 1, 9) == []
    (thought,) = participant.thoughts
    assert (len(thought.tokens), thought.closed) == (2, True)
    last = service.calls[-1].texts
    assert before_question(last[0]) == "[Zorro - pensée] m0 m1 [Silence 0,1 s]"


def test_a_thought_ends_with_the_end_of_turn(sheet):
    service, participant = make(
        sheet, scorer=choose([("[Silence 0,2 s]", "4")]),
        generator=lambda text: (" court", True),
    )
    silence(participant, 20)
    assert participant.ask(0, 1, 7) == []
    (thought,) = participant.thoughts
    assert (len(thought.tokens), thought.closed) == (1, True)
    assert before_question(service.calls[-1].texts[-1]) == (
        "[Zorro - pensée] court [Silence 0,3 s]"
    )


def test_a_thought_ends_with_a_line_break(sheet):
    """Le saut de ligne finit la pensée ; ce qui le suit est ignoré."""
    sheet = dataclasses.replace(sheet, constraint=WITH_NEWLINE)
    service, participant = make(
        sheet, scorer=choose([("[Silence 0,2 s]", "4")]),
        generator=lambda text: (" court\n plus long", False),
    )
    silence(participant, 20)
    assert participant.ask(0, 1, 7) == []
    (thought,) = participant.thoughts
    assert (participant.thought_text(thought), thought.closed) == (" court", True)


class WeldedLineBreaks(FakeInferenceService):
    """Un double dont la génération soude le saut de ligne à la ponctuation qui
    le précède (« .\\n »), comme le tokeniseur de Muse Glimmer."""

    def generate(self, context, suffix, max_tokens, *rest):
        produced, end = self.generator(self.detokenize(context.tokens + tuple(suffix)))
        pieces = re.findall(r" ?\w+|[^\w ]+\n*", produced)[:max_tokens]
        return Generation("".join(pieces), tuple(self._id(p) for p in pieces), end)


def test_a_line_break_welded_to_a_full_stop_keeps_the_full_stop(sheet):
    """Le token « .\\n » porte un point avant le saut de ligne : le saut de
    ligne finit la pensée sans en faire partie, le token devient « . »."""
    sheet = dataclasses.replace(sheet, constraint=WITH_NEWLINE)
    service = WeldedLineBreaks(scorer=choose([("[Silence 0,2 s]", "4")]),
                               generator=lambda text: (" Bon.\n Suite", False))
    participant = LlmParticipant("zorro", make_participants(), service, sheet, "Profil.",
                                 rng=random.Random(0))
    silence(participant, 20)
    participant.ask(0, 1, 9)
    (thought,) = participant.thoughts
    assert (participant.thought_text(thought), thought.closed) == (" Bon.", True)
    assert service.detokenize(thought.tokens) == " Bon."


def test_a_line_break_right_away_leaves_no_thought(sheet):
    """Un saut de ligne d'emblée : la pensée n'a pas de texte, elle est retirée."""
    sheet = dataclasses.replace(sheet, constraint=WITH_NEWLINE)
    service, participant = make(
        sheet, scorer=choose([("[Silence 0,2 s]", "4")]),
        generator=lambda text: (" \n plus long", False),
    )
    silence(participant, 20)
    participant.ask(0, 1, 7)
    assert participant.thoughts == []


def test_truncation_folds_the_thoughts(sheet):
    service, participant = make(
        sheet, scorer=choose([("[Silence 0,2 s]", "4")]),
        generator=lambda text: (words(20), False),
    )
    silence(participant, 20)
    participant.ask(0, 1, 9)
    feed(participant, Kind.TRUNCATE, Marker(0, 6))
    (thought,) = participant.thoughts
    assert (len(thought.tokens), thought.closed) == (3, False)
    # une action d'un autre à la frontière où la pensée commence : elle reste,
    # vide et en cours
    feed(participant, Kind.TRUNCATE, Marker(0, 3))
    (thought,) = participant.thoughts
    assert (thought.tokens, thought.closed) == ([], False)
    feed(participant, Kind.TRUNCATE, Marker(0, 2))
    assert participant.thoughts == []


# --- génération ---------------------------------------------------------------


def test_a_final_segment_opens_the_locution(sheet):
    service, participant = make(sheet, generator=lambda text: (" Bonjour à tous.", True))
    silence(participant, 10)
    segment = participant.generate()
    assert (segment.text, segment.final) == ("Bonjour à tous.", True)
    (call,) = service.calls
    assert call.deadline == (0, 11)
    assert call.texts[0].endswith("[Silence 1,0 s]\n[Zorro parle] <ta parole>\n<parler> Zorro"
                                  "\n</utilisateur><reponse>\n[Silence 1,0 s]\n[Zorro parle]")


def test_a_segment_is_cut_at_the_last_word_end(sheet):
    service, participant = make(sheet, generator=lambda text: (" un deux trois quatre cinq", True))
    silence(participant, 10)
    segment = participant.generate()
    assert (segment.text, segment.final) == ("un deux trois", False)


def test_a_continuation_starts_with_a_space(sheet):
    service, participant = make(sheet, generator=lambda text: (" et voilà.", True))
    open_with(participant, "zorro", "Bonjour", (3, 7))
    segment = participant.generate()
    assert (segment.text, segment.final) == (" et voilà.", True)
    assert service.calls[0].texts[0].endswith("<reponse>\n[Zorro parle] Bonjour")


def test_an_empty_answer_ends_the_locution(sheet):
    service, participant = make(sheet, generator=lambda text: ("", True))
    silence(participant, 3)
    segment = participant.generate()
    assert (segment.text, segment.final) == ("", True)


def test_a_line_break_ends_the_locution_and_what_follows_is_ignored(sheet):
    sheet = dataclasses.replace(sheet, constraint=WITH_NEWLINE)
    service, participant = make(
        sheet, generator=lambda text: (" Bonjour à tous.\nMoi aussi", False))
    silence(participant, 10)
    segment = participant.generate()
    assert (segment.text, segment.final) == ("Bonjour à tous.", True)


def test_a_line_break_ends_a_continuation(sheet):
    sheet = dataclasses.replace(sheet, constraint=WITH_NEWLINE)
    service, participant = make(sheet, generator=lambda text: (" et voilà\nAutre chose", False))
    open_with(participant, "zorro", "Bonjour", (3, 7))
    segment = participant.generate()
    assert (segment.text, segment.final) == (" et voilà", True)


def test_a_line_break_right_away_ends_the_locution_empty(sheet):
    sheet = dataclasses.replace(sheet, constraint=WITH_NEWLINE)
    service, participant = make(sheet, generator=lambda text: (" \nAutre chose", False))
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
            outcome.append(participant.ask(0, 1, 6, request_id=7))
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
    assert participant.ask(0, 1, 6, request_id=8) == []


def test_a_request_cancelled_before_its_call_fails_at_once(sheet):
    """L'annulation arrivée entre le début de la demande dans le pilote et la
    création de son jeton n'est pas perdue."""
    service, participant = make(sheet)
    silence(participant, 10)
    participant.cancel(4)
    with pytest.raises(RequestCancelled):
        participant.ask(0, 1, 4, request_id=4)
    assert service.calls == []


def test_a_stale_cancellation_is_forgotten(sheet):
    """L'annulation d'une demande déjà finie n'atteint pas les suivantes."""
    service, participant = make(sheet)
    silence(participant, 10)
    assert participant.ask(0, 1, 4, request_id=4) == []
    participant.cancel(4)
    assert participant.ask(0, 4, 7, request_id=5) == []
    assert participant.ask(0, 7, 10) == []


def test_a_non_breaking_space_does_not_end_a_word(sheet):
    service, participant = make(sheet, generator=lambda text: (" Oui, bien sûr !", False))
    silence(participant, 10)
    segment = participant.generate()
    assert (segment.text, segment.final) == ("Oui, bien", False)


def test_a_short_blank_generation_ends_the_locution(sheet):
    """Une génération plus courte que demandée : le modèle a fini."""
    service, participant = make(sheet, generator=lambda text: ("   ", False))
    silence(participant, 10)
    segment = participant.generate()
    assert (segment.text, segment.final) == ("", True)
    assert [(c.kind, c.max_tokens) for c in service.calls] == [("generate", 4)]


class NbspTokens(FakeInferenceService):
    """Un double dont la tokenisation rend l'espace insécable (U+00A0) en
    token seul, comme le tokeniseur de Gemma 4."""

    def split(self, produced: str) -> list[str]:
        return re.findall(r"\xa0|\S+| ", produced)


def test_blanks_of_no_break_spaces_end_the_locution_empty(sheet):
    """Le modèle ne rend que des blancs, insécables compris : ce ne sont pas
    des mots (spec I.4) — la locution s'achève sans texte (III.1)."""
    service = NbspTokens(generator=lambda text: (" \xa0 \xa0 \xa0 \xa0", False))
    participant = LlmParticipant("zorro", make_participants(), service, sheet, "Profil.",
                                 rng=random.Random(0))
    silence(participant, 10)
    segment = participant.generate()
    assert (segment.text, segment.final) == ("", True)


def test_no_break_spaces_before_the_first_word_do_not_end_the_locution(sheet):
    """Des insécables avant le premier mot : le mot est repris avec ce qui le
    précède (l'insécable soude, spec I.4), et la locution continue sur le
    flux."""
    service = NbspTokens(generator=lambda text: (" \xa0 \xa0 Bonjour à tous", False))
    participant = LlmParticipant("zorro", make_participants(), service, sheet, "Profil.",
                                 rng=random.Random(0))
    silence(participant, 10)
    take_floor(participant)
    first = participant.generate()
    assert (first.text, first.final) == ("\xa0 \xa0 Bonjour", False)
    text, cuts = locution_content(first.text.lstrip())
    feed(participant, Kind.EXTEND_LOCUTION, text, cuts)
    second = participant.generate()
    assert (second.text, second.final) == (" à tous", True)


def test_a_replaced_event_is_rendered_anew(sheet):
    """Un événement remplacé par un autre de même forme (même durée, même fin)
    n'est pas confondu avec lui."""
    service, participant = make(sheet, generator=lambda text: ("", True))
    open_with(participant, "alice", "Oui.", (4,))
    feed(participant, Kind.END_EVENT, EndCause.STOP_SPEAKING, "alice")
    first = service.detokenize(participant.speech_prompt())
    assert "[MJ Alice parle] Oui." in first
    feed(participant, Kind.TRUNCATE, Marker(0, 0))
    open_with(participant, "alice", "Non.", (4,))
    feed(participant, Kind.END_EVENT, EndCause.STOP_SPEAKING, "alice")
    second = service.detokenize(participant.speech_prompt())
    assert "[MJ Alice parle] Non." in second and "Oui." not in second


def test_speech_cannot_glue_onto_the_last_word(sheet):
    """« J'aime le chat » ne peut pas devenir « J'aime le chaton » : la parole
    générée commence par une espace (la contrainte du double la vérifie)."""
    service, participant = make(sheet, generator=lambda text: ("on du voisin.", True))
    open_with(participant, "zorro", "J'aime le chat", (1, 6, 9, 14))
    with pytest.raises(ValueError, match="hors contrainte"):
        participant.generate()
    service.generator = lambda text: (" du voisin.", True)
    assert participant.generate().text == " du voisin."


def test_a_continuation_has_a_single_leading_space(sheet):
    service, participant = make(sheet, generator=lambda text: ("   et voilà.", True))
    open_with(participant, "zorro", "Bonjour", (3, 7))
    assert participant.generate().text == " et voilà."


def test_the_state_says_who_just_started_and_who_cut_me(sheet):
    from jidar.participants.llm.actions import situation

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
    service, participant = make(sheet, scorer=choose([("[Silence 0,2 s]", "2")]))
    records = []
    participant.decision_journal = records.append
    silence(participant, 3)
    participant.ask(0, 1, 4)
    assert [(r["boundary"], r["action"]) for r in records] == [(2, "rien"), (3, "parole")]
    assert records[1]["raw"]["parole"] == 1.0
    text = service.detokenize(records[1]["prompt"])
    assert "[Silence 0,2 s]\n<agir> Zorro, à cet instant (silence depuis 0,2 s) :" in text


def test_the_trace_gives_each_decision_with_its_whole_score(sheet):
    """Les tokens hors candidats que rend le service sont tracés ; leur masse
    revient à « ne rien faire » (spec III.2)."""
    def scorer(text, candidates):
        line = before_question(text)
        return {"2": 0.6, "1": 0.3, "Bonjour": 0.1} if line == "[Silence 0,2 s]" else {"1": 1.0}
    service, participant = make(sheet, scorer=scorer)
    records = []
    participant.trace = records.append
    silence(participant, 3)
    assert participant.ask(0, 1, 4) == [Interruption(boundary=3, kind=Action.TAKE_FLOOR)]
    assert [(r["kind"], r["event_index"], r["boundary"], r["action"]) for r in records] == [
        ("decision", 0, 2, "rien"), ("decision", 0, 3, "parole"),
    ]
    record = records[1]
    assert record["options"] == ["rien", "parole", "lever_main", "penser", "aparte"]
    assert record["digits"] == participant.action_tokens[:5]
    assert record["scores"][service.tokenize("Bonjour")[0]] == 0.1
    assert record["raw"] == {"rien": 0.3, "parole": 0.6, "lever_main": 0.0, "penser": 0.0,
                             "aparte": 0.0}
    assert record["corrected"]["parole"] == pytest.approx(0.6)
    assert record["corrected"]["rien"] == pytest.approx(0.4)
    assert "[Silence 0,2 s]\n<agir>" in service.detokenize(record["prompt"])


def test_the_trace_gives_each_take_of_a_thought(sheet):
    service, participant = make(
        sheet, scorer=choose([("[Silence 0,2 s]", "4")]),
        generator=lambda text: (words(20), False),
    )
    records = []
    participant.trace = records.append
    silence(participant, 20)
    participant.ask(0, 1, 6)
    participant.ask(0, 6, 10)
    first, second = [r for r in records if r["kind"] == "thought"]
    assert (first["start"], first["at"], first["ticks"]) == (3, 3, [" m0", " m1", " m2"])
    assert (first["taken"], len(first["raw"]), first["finished"]) == ((0, 3), 4, False)
    assert service.detokenize(first["prompt"]).endswith("[Zorro - pensée]")
    assert (second["at"], second["ticks"], second["taken"]) == (
        6, [" m3", " m4", " m5", " m6"], (3, 7))
    assert second["prompt"] == first["prompt"]
    assert service.detokenize(second["raw"]) == words(8)


def test_the_trace_gives_each_speech_segment(sheet):
    service, participant = make(sheet, generator=lambda text: (" un deux trois quatre cinq", True))
    records = []
    participant.trace = records.append
    silence(participant, 10)
    take_floor(participant)
    participant.generate()
    feed(participant, Kind.EXTEND_LOCUTION, "un deux trois", (3, 8, 13))
    participant.generate()
    first, second = records
    assert (first["kind"], first["event_index"], first["boundary"]) == ("speech", 1, 1)
    assert (first["text"], first["final"], first["taken"]) == ("un deux trois", False, (0, 3))
    assert service.detokenize(first["raw"]) == " un deux trois quatre"
    assert (second["event_index"], second["boundary"]) == (1, 4)
    assert (second["text"], second["final"], second["taken"]) == (" quatre cinq", True, (3, 5))
    assert second["prompt"] == first["prompt"]


def test_the_first_segment_of_the_opened_locution_has_no_leading_space(sheet):
    """Le moteur ouvre la locution (vide) avant de demander le premier
    segment (conception 7.4)."""
    service, participant = make(sheet, generator=lambda text: (" Je frappe.", True))
    silence(participant, 10)
    take_floor(participant)
    segment = participant.generate()
    assert (segment.text, segment.final) == ("Je frappe.", True)
    (call,) = service.calls
    assert call.deadline == (1, 1)
    assert call.texts[0].count("[Zorro parle]") == 2  # au transcript, et pré-rempli


def test_cancel_interrupts_a_generation_in_progress(sheet):
    service, participant = make(sheet, generator=lambda text: (" Oui.", True))
    silence(participant, 10)
    take_floor(participant)
    service.gate.clear()
    outcome = []

    def call():
        try:
            outcome.append(participant.generate(request_id=3))
        except RequestCancelled:
            outcome.append("annulé")

    thread = threading.Thread(target=call)
    thread.start()
    assert service.waiting.wait(2)
    participant.cancel(3)
    thread.join(2)
    assert outcome == ["annulé"]


def block_after_generate(service):
    """Le double bloque, après chaque génération, l'appel qui la suit."""
    original = service.generate

    def generate(*args, **kwargs):
        out = original(*args, **kwargs)
        service.gate.clear()
        return out

    service.generate = generate


def cancel_when_blocked(service, participant, call, request_id):
    """Lance `call` dans un fil, l'annule quand il attend au double ; son issue."""
    outcome = []

    def run():
        try:
            outcome.append(call())
        except RequestCancelled:
            outcome.append("annulé")

    thread = threading.Thread(target=run)
    thread.start()
    assert service.waiting.wait(2)
    participant.cancel(request_id)
    thread.join(2)
    service.gate.set()
    return outcome


def thinker(sheet):
    """Zorro se met à penser à 0,2 s de silence."""
    return make(sheet, scorer=choose([("[Silence 0,2 s]", "4")]),
                generator=lambda text: (words(20), False))


def test_a_thought_started_by_a_cancelled_request_disappears(sheet):
    service, participant = thinker(sheet)
    silence(participant, 20)
    block_after_generate(service)  # la pensée commencée, l'appel suivant attend
    outcome = cancel_when_blocked(
        service, participant, lambda: participant.ask(0, 1, 6, request_id=1), 1)
    assert outcome == ["annulé"]
    assert participant.thoughts == []


def test_a_thought_extended_by_a_cancelled_request_is_restored(sheet):
    service, participant = thinker(sheet)
    silence(participant, 20)
    participant.ask(0, 1, 6)
    (thought,) = participant.thoughts
    assert (len(thought.tokens), thought.closed) == (3, False)
    block_after_generate(service)  # la pensée prolongée de 4 tokens, puis l'attente
    outcome = cancel_when_blocked(
        service, participant, lambda: participant.ask(0, 6, 10, request_id=2), 2)
    assert outcome == ["annulé"]
    assert participant.thoughts == [thought]
    assert (len(thought.tokens), thought.closed) == (3, False)


def test_the_lot_trunk_stops_before_the_word_cut_at_its_start(sheet):
    service, participant = make(sheet)
    open_with(participant, "alice", "Bonjour à tous", (1, 4, 8, 10, 14))
    contexts = []
    score = service.score

    def spy(context, *args):
        contexts.append(context)
        return score(context, *args)

    service.score = spy
    participant.ask(0, 2, 4)  # « Bon|jour » : le lot commence en plein mot
    assert service.detokenize(contexts[0].tokens).endswith("[MJ Alice parle]")


def test_a_low_mass_is_reported_once_per_lot(sheet, caplog):
    service, participant = make(sheet, scorer=lambda text, c: {"9": 0.9, "1": 0.1})
    silence(participant, 10)
    participant.ask(0, 1, 6)
    warnings = [r for r in caplog.records if "mal comprise" in r.getMessage()]
    assert len(warnings) == 1


def test_missing_scores_are_an_error(sheet):
    service, participant = make(sheet)
    silence(participant, 10)
    service.score = lambda context, branches, *args: [{} for _ in branches[1:]]
    with pytest.raises(ValueError):
        participant.ask(0, 1, 6)


def test_no_lot_on_an_aside_event(sheet):
    _, participant = make(sheet)
    feed(participant, Kind.ADD_EVENT, EventType.ASIDE_START,
         frozenset({"alice", "benjamin", "zorro"}), {"participants": ["alice", "zorro"]})
    with pytest.raises(ValueError, match="aside"):
        possible_actions(participant.replica, "zorro", Marker(0, 1), False)


def test_a_cancel_after_the_last_service_call_still_cancels(sheet):
    """L'annulation arrive après le dernier appel au service (« penser » tiré à
    la dernière frontière du lot) : l'appel lève quand même
    `RequestCancelled`, et la pensée commencée disparaît."""
    service, participant = make(sheet, scorer=choose([("[Silence 0,2 s]", "4")]))
    silence(participant, 20)

    def journal(record):
        if record["action"] == "penser":  # la dernière décision, après le dernier appel
            participant.cancel(7)

    participant.decision_journal = journal
    with pytest.raises(RequestCancelled):
        participant.ask(0, 1, 3, request_id=7)  # penser à 3 : la fin du lot
    assert participant.thoughts == []


def test_a_cancelled_error_without_cancel_goes_up_as_it_is(sheet):
    """Un `Cancelled` que personne n'a demandé n'est pas une annulation : il
    remonte, et le pilote le signale, au lieu d'une réponse jetée en
    silence."""
    service, participant = make(sheet)
    silence(participant, 10)

    def score(*args):
        raise Cancelled()

    service.score = score
    with pytest.raises(Cancelled):
        participant.ask(0, 1, 6, request_id=1)


def test_a_thought_stopped_by_a_cancelled_request_is_restored(sheet):
    stopping = {"on": False}

    def scorer(text, candidates):
        if stopping["on"]:
            return {"4": 1.0}  # arrêter de penser
        return {"4" if before_question(text) == "[Silence 0,2 s]" else "1": 1.0}

    service, participant = make(sheet, scorer=scorer, generator=lambda text: (words(20), False))
    silence(participant, 20)
    participant.ask(0, 1, 6)
    (thought,) = participant.thoughts
    stopping["on"] = True
    original = service.score

    def score_then_block(*args, **kwargs):
        out = original(*args, **kwargs)
        service.gate.clear()  # la pensée arrêtée, l'appel suivant attend
        return out

    service.score = score_then_block
    outcome = cancel_when_blocked(
        service, participant, lambda: participant.ask(0, 6, 10, request_id=2), 2)
    assert outcome == ["annulé"]
    assert participant.thoughts == [thought]
    assert (len(thought.tokens), thought.closed) == (3, False)


def test_a_thought_dropped_by_a_cancelled_request_is_restored(sheet):
    """Une pensée sans token, finie par la fin de tour du modèle, est retirée ;
    l'appel annulé la rend."""
    empty = {"on": False}
    service, participant = make(
        sheet, scorer=choose([("[Silence 0,2 s]", "4")]),
        generator=lambda text: ("", True) if empty["on"] else (words(20), False),
    )
    silence(participant, 20)
    participant.ask(0, 1, 3)  # pensée commencée en 3, sans token
    (thought,) = participant.thoughts
    empty["on"] = True
    block_after_generate(service)
    outcome = cancel_when_blocked(
        service, participant, lambda: participant.ask(0, 3, 6, request_id=2), 2)
    assert outcome == ["annulé"]
    assert participant.thoughts == [thought]
    assert (len(thought.tokens), thought.closed) == (0, False)


def test_the_participant_hands_the_declared_end_token_to_the_service(sheet):
    import dataclasses

    service = FakeInferenceService()
    LlmParticipant("zorro", make_participants(), service,
                   dataclasses.replace(sheet, end_token="<|return|>"), "Profil.")
    assert service.skeleton_requests == [({}, "<|return|>", None)]


def test_the_participant_hands_the_declared_reply_suffix_to_the_service(sheet):
    import dataclasses

    service = FakeInferenceService()
    LlmParticipant("zorro", make_participants(), service,
                   dataclasses.replace(sheet, reply_suffix=" to=user"), "Profil.")
    assert service.skeleton_requests == [({}, None, " to=user")]


def test_a_real_error_during_a_cancelled_request_goes_up(sheet):
    """Le service échoue au moment où la demande est annulée : l'erreur
    remonte (le pilote la signale) au lieu d'une annulation, et les pensées
    sont quand même rendues."""
    service, participant = make(sheet, scorer=choose([("[Silence 0,2 s]", "4")]),
                                generator=lambda text: (words(20), False))
    silence(participant, 20)
    original = service.score
    calls = []

    def score(*args):
        calls.append(1)
        if len(calls) == 2:  # après la pensée commencée
            participant.cancel(5)
            raise RuntimeError("défaut du service")
        return original(*args)

    service.score = score
    with pytest.raises(RuntimeError):
        participant.ask(0, 1, 6, request_id=5)
    assert participant.thoughts == []


def test_a_request_without_number_cannot_be_cancelled(sheet):
    _, participant = make(sheet)
    with pytest.raises(TypeError):
        participant.cancel(None)


def test_the_diagnostic_api_gives_what_a_lot_asks(sheet):
    """La question `<agir>` d'une frontière, les tokens des numéros et la
    contrainte de la parole : ce que les expériences évaluent elles-mêmes."""
    service, participant = make(sheet)
    silence(participant, 10)
    tokens, options = participant.question(0, 3)
    assert options[:2] == [LlmAction.NOTHING, LlmAction.TAKE_FLOOR]
    assert before_question(service.detokenize(tokens)) == "[Silence 0,2 s]"
    assert [service.detokenize([t]) for t in participant.action_tokens] == [
        str(n) for n in range(1, 10)
    ]
    assert participant.speech_constraint == r"( [^\n]*)?"
