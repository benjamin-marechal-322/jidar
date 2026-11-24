"""Construction des prompts, forme A (conception 7.3)."""

import re

import pytest

from jidar.inference import FAKE_SKELETON, FakeInferenceService
from jidar.participants.llm.actions import label, possible_actions
from jidar.participants.llm.prompt import PromptBuilder, Thought, table_line, thought_text
from jidar.transcript import AnnotationType, EndCause, Marker

from .helpers import head, make_builder, make_replica, say, seen

ALL = frozenset({"alice", "benjamin", "zorro"})


def alice_then_silence():
    replica = make_replica()
    say(replica, "alice", "Vous arrivez devant la porte. Que faites-vous ?")
    replica.end_event(EndCause.STOP_SPEAKING, "alice")
    replica.add_silence(30)
    return replica


def test_speech_prompt_marks_the_reply_and_quotes_the_end_of_the_transcript():
    """La place de la réponse est marquée ; la réponse commence par les douze
    derniers mots ou balises du transcript, à travers les lignes."""
    service, builder = make_builder()
    replica = alice_then_silence()
    text = service.detokenize(builder.speech(replica))
    assert text == (
        head()
        + "[MJ Alice parle] Vous arrivez devant la porte. Que faites-vous ?\n"
        + "[Silence 3,0 s]\n[Zorro parle] <ta parole>\n<parler> Zorro"
        + FAKE_SKELETON.user_to_assistant
        + "[MJ Alice parle] Vous arrivez devant la porte. Que faites-vous ?\n"
        + "[Silence 3,0 s]\n[Zorro parle]"
    )


def test_the_quote_keeps_the_header_of_its_first_line():
    """Douze unités tombant juste après l'en-tête : la ligne est citée entière."""
    service, builder = make_builder()
    replica = make_replica()
    say(replica, "alice", "un deux trois quatre cinq six sept huit neuf dix")
    replica.end_event(EndCause.STOP_SPEAKING, "alice")
    replica.add_silence(5)
    text = service.detokenize(builder.speech(replica))
    assert text.endswith(
        FAKE_SKELETON.user_to_assistant
        + "[MJ Alice parle] un deux trois quatre cinq six sept huit neuf dix\n"
        "[Silence 0,5 s]\n[Zorro parle]"
    )


def test_a_quote_cut_inside_a_line_keeps_its_header_and_an_ellipsis():
    """Coupée au milieu d'une locution, la citation dit encore qui parlait :
    sans l'en-tête, un fragment de l'autre se lisait comme le sien."""
    service, builder = make_builder()
    replica = make_replica()
    say(replica, "alice", "zéro un deux trois quatre cinq six sept huit neuf dix")
    replica.end_event(EndCause.TAKE_FLOOR, "zorro")
    text = service.detokenize(builder.speech(replica))
    assert text.endswith(
        FAKE_SKELETON.user_to_assistant
        + "[MJ Alice parle] … un deux trois quatre cinq six sept huit neuf dix"
        " [Zorro coupe la parole]\n[Zorro parle]"
    )


def test_speech_prompt_prefills_the_last_units_of_the_open_locution():
    service, builder = make_builder()
    replica = make_replica()
    say(replica, "zorro", "un deux trois quatre cinq six sept huit neuf dix onze douze treize")
    text = service.detokenize(builder.speech(replica))
    line = "[Zorro parle] un deux trois quatre cinq six sept huit neuf dix onze douze treize"
    assert text.endswith(
        line + " <ta parole>\n<parler> Zorro" + FAKE_SKELETON.user_to_assistant
        + "[Zorro parle] … deux trois quatre cinq six sept huit neuf dix onze douze treize"
    )


def test_transcript_until_a_marker_cuts_the_event():
    service, builder = make_builder()
    replica = alice_then_silence()
    tokens = builder.transcript(replica, Marker(1, 13))
    assert seen(service, tokens) == (
        "[MJ Alice parle] Vous arrivez devant la porte. Que faites-vous ?\n[Silence 1,2 s]"
    )
    assert seen(service, builder.transcript(replica, Marker(1, 0))) == (
        "[MJ Alice parle] Vous arrivez devant la porte. Que faites-vous ?"
    )


def test_transcript_mid_word_is_tokenized_with_the_partial_word():
    service, builder = make_builder()
    replica = make_replica()
    say(replica, "alice", "Bonjour")
    event = replica.event(0)
    assert event.duration_ticks >= 2
    text = seen(service, builder.transcript(replica, Marker(0, 2)))
    assert text == "[MJ Alice parle] " + event.text[: event.cuts[1]]


def test_transcript_tokens_are_stable_as_an_event_grows():
    service, builder = make_builder()
    replica = alice_then_silence()
    event = replica.event(0)
    word_ends = [b for b in range(1, event.duration_ticks + 1)
                 if b == event.duration_ticks or event.text[event.cuts[b - 1]] == " "]
    previous = None
    for boundary in word_ends:
        tokens = builder.transcript(replica, Marker(0, boundary))
        if previous is not None:
            assert tokens[: len(previous)] == previous
        previous = tokens


def test_unchanged_events_are_not_tokenized_again():
    service, builder = make_builder()
    replica = alice_then_silence()
    builder.transcript(replica)
    before = len(service.tokenized)
    replica.extend_silence(5)
    builder.transcript(replica)
    added = service.tokenized[before:]
    assert all("Vous" not in text for text in added)


def test_agir_prompt_lists_the_numbered_actions():
    service, builder = make_builder()
    replica = alice_then_silence()
    labels = ["Ne rien faire", "Prendre la parole"]
    tokens = builder.agir(replica, Marker(1, 24), [], "silence depuis 2,3 s", labels)
    assert service.detokenize(tokens) == (
        head()
        + "[MJ Alice parle] Vous arrivez devant la porte. Que faites-vous ?\n[Silence 2,3 s]"
        + "\n<agir> Zorro, à cet instant (silence depuis 2,3 s) :\n"
        + "1. Ne rien faire\n2. Prendre la parole\nRéponds par un seul chiffre."
        + FAKE_SKELETON.user_to_assistant
    )


def test_the_raised_hands_are_recalled_before_the_task():
    """À la fin du message utilisateur, juste avant la balise : qui a la main
    levée, ton participant compris (« toi »)."""
    service, builder = make_builder()
    replica = alice_then_silence()
    replica.add_annotation(AnnotationType.HAND_RAISE, "benjamin", ALL)
    replica.extend_silence(3)
    replica.add_annotation(AnnotationType.HAND_RAISE, "zorro", ALL)
    replica.extend_silence(3)
    text = service.detokenize(builder.speech(replica))
    assert "[Zorro parle] <ta parole>\nMains levées : Benjamin et toi.\n<parler> Zorro" in text
    labels = ["Ne rien faire"]
    one = builder.raised_hands(replica, Marker(1, 33))
    assert one == "Main levée : Benjamin."
    tokens = builder.agir(replica, Marker(1, 33), [], "silence", labels)
    assert "\nMain levée : Benjamin.\n<agir> Zorro, à cet instant (silence)" in (
        service.detokenize(tokens)
    )


def test_a_causal_question_does_not_see_the_hands_raised_at_its_frontier():
    service, builder = make_builder()
    replica = alice_then_silence()
    replica.add_annotation(AnnotationType.HAND_RAISE, "benjamin", ALL)
    replica.extend_silence(3)
    assert builder.raised_hands(replica, Marker(1, 31), causal=True) == ""
    assert builder.raised_hands(replica, Marker(1, 31)) == "Main levée : Benjamin."
    assert builder.raised_hands(replica, Marker(1, 32), causal=True) == "Main levée : Benjamin."


def test_nobody_with_a_raised_hand_adds_no_line():
    service, builder = make_builder()
    text = service.detokenize(builder.speech(alice_then_silence()))
    assert "<ta parole>\n<parler> Zorro" in text


def thought(service, text, start=24, closed=False):
    tokens = service.tokenize(text)
    return Thought(event_index=1, start=start, tokens=tokens, closed=closed)


def test_a_closed_thought_freezes_the_silence_then_it_resumes():
    """Exemple de la spec III.4 : silence de 2,3 s, pensée de 6 tokens, puis
    silence de 1,0 s."""
    service, builder = make_builder()
    replica = alice_then_silence()
    replica.extend_silence(9)
    done = thought(service, " Suis-je sûr qu'il est vide ?", closed=True)
    assert len(done.tokens) == 6
    text = seen(service, builder.transcript(replica, None, [done]))
    assert text.endswith(
        "[Silence 2,3 s]\n[Zorro - pensée] Suis-je sûr qu'il est vide ? [Silence 1,0 s]"
    )


def test_an_open_thought_shows_its_tokens_up_to_the_marker():
    service, builder = make_builder()
    replica = alice_then_silence()
    going = thought(service, " Suis-je sûr qu'il est vide ?")
    text = seen(service, builder.transcript(replica, Marker(1, 26), [going]))
    assert text.endswith("[Silence 2,3 s]\n[Zorro - pensée] Suis-je sûr")


def test_an_annotation_during_a_thought_is_inserted_in_it():
    service, builder = make_builder()
    replica = make_replica()
    replica.add_silence(25)
    replica.add_annotation(AnnotationType.HAND_RAISE, "benjamin", ALL)
    replica.extend_silence(10)
    going = Thought(0, 24, service.tokenize(" un deux trois quatre"), closed=True)
    text = seen(service, builder.transcript(replica, None, [going]))
    assert text == (
        "[Silence 2,3 s]\n[Zorro - pensée] un deux [Benjamin lève la main] trois quatre"
        " [Silence 0,8 s]"
    )


def test_a_thought_holds_only_the_annotations_it_perceives_inside_it():
    """Une demande d'aparté de Benjamin, que Zorro ne voit pas, et une main
    levée avant la pensée, qui reste dans le silence qui la précède."""
    service, builder = make_builder()
    replica = make_replica()
    replica.add_silence(20)
    replica.add_annotation(AnnotationType.HAND_RAISE, "benjamin", ALL)
    replica.extend_silence(5)
    replica.add_annotation(AnnotationType.ASIDE_REQUEST, "benjamin",
                           frozenset({"alice", "benjamin"}))
    replica.extend_silence(5)
    going = Thought(0, 24, service.tokenize(" un deux trois quatre"), closed=True)
    text = seen(service, builder.transcript(replica, None, [going]))
    assert text == (
        "[Silence 2,0 s] [Benjamin lève la main] [Silence 0,3 s]"
        "\n[Zorro - pensée] un deux trois quatre [Silence 0,3 s]"
    )


def test_the_quote_skips_the_events_the_participant_does_not_carry():
    service, builder = make_builder()
    replica = make_replica()
    say(replica, "alice", "Que faites-vous ?")
    replica.end_event(EndCause.STOP_SPEAKING, "alice")
    replica.skip_event()
    replica.add_silence(5)
    text = service.detokenize(builder.speech(replica))
    prefill = text.split(FAKE_SKELETON.user_to_assistant)[1]
    assert prefill == "[MJ Alice parle] Que faites-vous ?\n[Silence 0,5 s]\n[Zorro parle]"


def test_thinking_prompt_prefills_the_thought():
    service, builder = make_builder()
    replica = alice_then_silence()
    going = thought(service, " Suis-je")
    text = service.detokenize(builder.thinking(replica, going, [going]))
    assert text.endswith(
        "[Silence 2,3 s]\n[Zorro - pensée] Suis-je <ta pensée>\n<penser> Zorro"
        + FAKE_SKELETON.user_to_assistant
        + "[MJ Alice parle] Vous arrivez devant la porte. Que faites-vous ?\n"
        + "[Silence 2,3 s]\n[Zorro - pensée] Suis-je"
    )


def test_a_long_thought_is_quoted_after_its_header_and_an_ellipsis():
    service, builder = make_builder()
    replica = alice_then_silence()
    words = " un deux trois quatre cinq six sept huit neuf dix onze douze treize"
    going = thought(service, words, start=11)
    text = service.detokenize(builder.thinking(replica, going, [going]))
    assert text.endswith(
        FAKE_SKELETON.user_to_assistant
        + "[Zorro - pensée] … deux trois quatre cinq six sept huit neuf dix onze douze treize"
    )


def test_thinking_prompt_for_a_new_thought_opens_its_line():
    service, builder = make_builder()
    replica = alice_then_silence()
    new = Thought(event_index=1, start=24)
    text = service.detokenize(builder.thinking(replica, new, [new]))
    assert text.endswith(
        "[Silence 2,3 s]\n[Zorro - pensée] <ta pensée>\n<penser> Zorro"
        + FAKE_SKELETON.user_to_assistant
        + "[MJ Alice parle] Vous arrivez devant la porte. Que faites-vous ?\n"
        + "[Silence 2,3 s]\n[Zorro - pensée]"
    )


def test_a_causal_transcript_leaves_out_the_annotations_of_its_frontier():
    """Spec III.2, I.3 : pour une décision à une frontière, ses annotations
    relèvent de ce qui suit."""
    service, builder = make_builder()
    replica = make_replica()
    replica.add_silence(25)
    replica.add_annotation(AnnotationType.HAND_RAISE, "benjamin", ALL)
    replica.extend_silence(10)
    shown = seen(service, builder.transcript(replica, Marker(0, 26)))
    assert shown == "[Silence 2,5 s] [Benjamin lève la main]"
    causal = seen(service, builder.transcript(replica, Marker(0, 26), causal=True))
    assert causal == "[Silence 2,5 s]"
    after = seen(service, builder.transcript(replica, Marker(0, 27), causal=True))
    assert after == "[Silence 2,5 s] [Benjamin lève la main] [Silence 0,1 s]"


def test_two_thoughts_in_one_silence():
    service, builder = make_builder()
    replica = make_replica()
    replica.add_silence(15)
    first = Thought(0, 6, service.tokenize(" un deux"), closed=True)
    second = Thought(0, 11, service.tokenize(" trois quatre"), closed=True)
    text = seen(service, builder.transcript(replica, None, [first, second]))
    assert text == (
        "[Silence 0,5 s]\n[Zorro - pensée] un deux [Silence 0,3 s]"
        "\n[Zorro - pensée] trois quatre [Silence 0,3 s]"
    )


def test_the_quote_leaves_out_discrete_actions():
    """La citation du pré-remplissage garde les événements et les paroles, pas
    les mains levées : un silence coupé par une main redevient un seul
    silence."""
    service, builder = make_builder()
    replica = make_replica()
    say(replica, "alice", "Que faites-vous ?")
    replica.end_event(EndCause.STOP_SPEAKING, "alice")
    replica.add_silence(5)
    replica.add_annotation(AnnotationType.HAND_RAISE, "benjamin", ALL)
    replica.extend_silence(3)
    text = service.detokenize(builder.speech(replica))
    transcript, prefill = text.split(FAKE_SKELETON.user_to_assistant)
    assert "[Benjamin lève la main]" in transcript
    assert prefill == "[MJ Alice parle] Que faites-vous ?\n[Silence 0,8 s]\n[Zorro parle]"


# --- forme `question` ---------------------------------------------------------

QUESTION_HEAD = (
    FAKE_SKELETON.before_system + "Consignes." + FAKE_SKELETON.system_to_user
    + "Profil de Zorro.\n\n<transcript>\n"
)


def question_labels(replica, marker, thinking=False):
    options = possible_actions(replica, "zorro", marker, thinking)
    return [label(a, replica, "zorro", marker, thinking, {}, "question") for a in options]


def test_question_form_closes_the_transcript_and_asks_what_happens_now():
    service, builder = make_builder(form="question")
    replica = alice_then_silence()
    replica.add_annotation(AnnotationType.HAND_RAISE, "benjamin", ALL)
    replica.extend_silence(3)
    marker = Marker(1, 33)
    labels = question_labels(replica, marker)
    tokens = builder.agir(replica, marker, [], "silence depuis 3,2 s", labels)
    assert service.detokenize(tokens) == (
        QUESTION_HEAD
        + "[MJ Alice parle] Vous arrivez devant la porte. Que faites-vous ?\n"
        + "[Silence 3,0 s] [Benjamin lève la main] [Silence 0,2 s]\n</transcript>\n\n"
        + "Instant présent : Silence depuis 3,2 s.\nMain levée : Benjamin.\n\n"
        + "Que fait Zorro à cet instant précis ?\n"
        + "1. Ne rien faire (laisser durer le silence au moins 0,1 s de plus)\n"
        + "2. Prendre la parole immédiatement\n3. Lever la main immédiatement\n"
        + "4. Te mettre immédiatement à réfléchir en silence\n"
        + "5. Demander immédiatement un aparté au MJ\n"
        + "Réponds par un seul chiffre." + FAKE_SKELETON.user_to_assistant
    )


def test_question_form_labels_while_someone_speaks():
    replica = make_replica()
    say(replica, "alice", "Vous arrivez devant la porte.")
    assert question_labels(replica, Marker(0, 3)) == [
        "Ne rien faire (écouter MJ Alice, au moins une syllabe de plus)",
        "Prendre la parole immédiatement (tu coupes MJ Alice)",
        "Lever la main immédiatement",
        "Demander immédiatement un aparté au MJ",
    ]


def test_question_form_speech_prompt_closes_the_transcript_before_the_task():
    service, builder = make_builder(form="question")
    text = service.detokenize(builder.speech(alice_then_silence()))
    assert text.endswith(
        "[Silence 3,0 s]\n[Zorro parle] <ta parole>\n</transcript>\n\n<parler> Zorro"
        + FAKE_SKELETON.user_to_assistant
        + "[MJ Alice parle] Vous arrivez devant la porte. Que faites-vous ?\n"
        + "[Silence 3,0 s]\n[Zorro parle]"
    )


def test_the_table_line_names_everyone_and_marks_the_participant():
    assert table_line(make_replica(), "zorro") == (
        "Autour de la table : MJ Alice, Benjamin et Zorro (toi)."
    )


def test_the_table_line_follows_the_profile():
    service = FakeInferenceService()
    builder = PromptBuilder(service, FAKE_SKELETON, "Consignes.", "Profil de Zorro.", "zorro",
                            "Zorro", table=table_line(make_replica(), "zorro"))
    text = service.detokenize(builder.speech(alice_then_silence()))
    assert ("Profil de Zorro.\n\nAutour de la table : MJ Alice, Benjamin et Zorro (toi).\n\n"
            "Transcript de la partie") in text


# --- règle de tokenisation (conception 7.3) -----------------------------------

#: Un tokeniseur à la manière de Muse Glimmer : une ponctuation garde l'espace
#: qui la précède et les sauts de ligne qui la suivent (« ?\\n », « ]\\n »).
#: Comme le pré-découpage de Muse Glimmer : la ponctuation soude les sauts de
#: ligne qui la suivent, et des espaces vont avec les sauts de ligne qui les
#: suivent (« \n»).
_WELDING = re.compile(r" ?[^\s\w]+\n*| ?\w+| *\n+| +")
#: Comme Gemma : les sauts de ligne à part, l'espace au début du mot.
_SPLITTING = re.compile(r"\n+| *[^ \n]+| +")


class WeldingService(FakeInferenceService):
    """Le double, avec un tokeniseur qui soude un saut de ligne à la
    ponctuation qui le précède."""

    pattern = _WELDING

    def tokenize(self, text):
        self.tokenized.append(text)
        return [self._id(piece) for piece in self.pattern.findall(text)]


class SplittingService(WeldingService):
    """Le double, avec un tokeniseur qui sépare les sauts de ligne."""

    pattern = _SPLITTING


def busy_table():
    """Plusieurs lignes, ponctuation en fin de ligne, une main levée dans un
    silence, une pensée en cours."""
    replica = make_replica()
    say(replica, "alice", "Vous arrivez devant la porte. Que faites-vous ?")
    replica.end_event(EndCause.STOP_SPEAKING, "alice")
    replica.add_silence(20)
    replica.add_annotation(AnnotationType.HAND_RAISE, "benjamin", ALL)
    replica.extend_silence(9)
    return replica


def prompts(service, builder, replica, going):
    labels = ["Ne rien faire", "Prendre la parole"]
    return {
        "agir": builder.agir(replica, Marker(1, 29), [going], "silence", labels),
        "parler": builder.speech(replica, [going]),
        "penser": builder.thinking(replica, going, [going]),
    }


def situations(service):
    """Des transcripts et des pensées où la règle a des jonctions à respecter :
    (nom, transcript, pensées, marqueur de la question, pensée à prolonger)."""
    table = busy_table()
    yield "table chargée", table, [], Marker(1, 29), None
    going = Thought(1, 24, [*service.tokenize(" Il"), *service.tokenize(" deu"),
                            *service.tokenize("x."), *service.tokenize(" Bon")])
    yield "pensée générée en morceaux", table, [going], Marker(1, 29), going
    yield "pensée qui commence", table, [Thought(1, 29, [])], Marker(1, 29), Thought(1, 29, [])
    yield "transcript vide", make_replica(), [], None, None
    mine = make_replica()
    say(mine, "zorro", "Je crois que")
    yield "ma locution ouverte", mine, [], Marker(0, 2), None
    cut = make_replica()
    say(cut, "alice", "Vous arrivez devant la porte. Que faites-vous ?")
    for boundary in range(1, cut.event(0).duration_ticks + 1):
        yield f"locution coupée à {boundary}", cut, [], Marker(0, boundary), None
    inside = make_replica()
    inside.add_silence(25)
    inside.add_annotation(AnnotationType.HAND_RAISE, "benjamin", ALL)
    inside.extend_silence(10)
    told = Thought(0, 24, service.tokenize(" un deux. trois quatre ?"), closed=True)
    yield "annotation dans une pensée", inside, [told], Marker(0, 35), None
    after = alice_then_silence()
    closed = Thought(1, 24, service.tokenize(" Vide ?"), closed=True)
    say(after, "benjamin", "Bon.")
    yield "pensée close puis une ligne", after, [closed], Marker(2, 1), None
    spaced = Thought(1, 24, service.tokenize(" Vide "))
    yield "pensée ouverte sur une espace", alice_then_silence(), [spaced], Marker(1, 27), spaced


@pytest.mark.parametrize("form", ["liste_etat", "question"])
@pytest.mark.parametrize("service_class, newline", [
    (FakeInferenceService, "debut"), (SplittingService, "debut"), (WeldingService, "fin")])
def test_assembled_tokens_are_those_of_the_whole_text(service_class, newline, form):
    """La règle : avec le réglage qui convient au tokeniseur, les tokens
    assemblés sont ceux du texte entier, pour chaque prompt et dans chaque
    situation. Un même constructeur fait les prompts d'une situation l'un
    après l'autre, et un constructeur neuf doit les refaire à l'identique, ce
    qui éprouve ses caches. Une pensée générée en tokens que le tokeniseur ne
    produirait pas pour son texte (« deu » puis « x ») est retokenisée ; une
    pensée ouverte sur une espace la laisse au mot qui viendra."""
    service = service_class()
    labels = ["Ne rien faire", "Prendre la parole"]
    for name, replica, thoughts, marker, going in situations(service):
        _, builder = make_builder(service, form=form, newline=newline)
        _, fresh = make_builder(service, form=form, newline=newline)
        built = {"parler": builder.speech(replica, thoughts)}
        if marker is not None:
            built["agir"] = builder.agir(replica, marker, thoughts, "silence", labels)
        if going is not None:
            built["penser"] = builder.thinking(replica, going, thoughts)
        for kind, tokens in built.items():
            assert tokens == service.tokenize(service.detokenize(tokens)), (name, kind)
        # les mêmes prompts, demandés à un constructeur neuf
        assert fresh.speech(replica, thoughts) == built["parler"], name
        if marker is not None:
            assert fresh.agir(replica, marker, thoughts, "silence", labels) == built["agir"]


def test_without_the_setting_the_welding_tokenizer_breaks_the_rule():
    """Le même tokeniseur avec le réglage `debut` : le saut de ligne commence
    le mot qui suit, et « ?\\n » devient « ? » puis « \\n » — l'écart que le
    réglage corrige."""
    service, builder = make_builder(WeldingService(), newline="debut")
    tokens = builder.speech(busy_table())
    assert tokens != service.tokenize(service.detokenize(tokens))


def test_the_end_setting_puts_the_line_break_at_the_end_of_the_previous_word():
    service, builder = make_builder(newline="fin")
    builder.transcript(alice_then_silence())
    assert " ?\n" in service.tokenized
    assert not any(text.startswith("\n") for text in service.tokenized)
    service, builder = make_builder(newline="debut")
    builder.transcript(alice_then_silence())
    assert "\n[Silence" in service.tokenized


def test_the_head_is_tokenized_in_one_block():
    """D'un bloc ; en `debut`, ses sauts de ligne finaux commencent le premier
    mot du transcript, en `fin`, ils restent à l'en-tête."""
    service, builder = make_builder()
    builder.speech(alice_then_silence())
    assert service.tokenized[0] == head().rstrip("\n")
    assert "\n\n[MJ" in service.tokenized
    service, builder = make_builder(newline="fin")
    builder.speech(alice_then_silence())
    assert service.tokenized[0] == head()


def test_with_the_end_setting_only_the_last_word_changes_when_a_line_follows():
    """En `fin`, une ligne nouvelle change le dernier mot de l'événement qui la
    précède (« ? » devient « ?\\n ») ; le reste du transcript ne bouge pas."""
    service, builder = make_builder(WeldingService(), newline="fin")
    replica = make_replica()
    say(replica, "alice", "Vous arrivez devant la porte. Que faites-vous ?")
    before = builder.transcript(replica)
    replica.end_event(EndCause.STOP_SPEAKING, "alice")
    replica.add_silence(5)
    after = builder.transcript(replica)
    assert after[: len(before) - 1] == before[:-1]
    assert service.detokenize(before[-1:]) == " ?"
    assert service.detokenize(after[len(before) - 1 : len(before)]) == " ?\n"


def test_an_unknown_newline_setting_is_refused():
    with pytest.raises(ValueError, match="saut de ligne"):
        make_builder(newline="milieu")


def test_an_empty_transcript_puts_the_question_right_after_the_head():
    """Rien à montrer avant la question : en `fin`, le saut de ligne qui la
    commence finit l'en-tête, retokenisé avec lui."""
    service, builder = make_builder(WeldingService(), newline="fin")
    replica = make_replica()
    replica.add_silence(1)
    tokens = builder.agir(replica, Marker(0, 0), [], "silence", ["Ne rien faire"])
    text = service.detokenize(tokens)
    assert text.startswith(head() + "\n<agir> Zorro")
    assert tokens == service.tokenize(text)


def test_a_thought_text_stops_at_its_line_break():
    assert thought_text(" Bon.\n Suite") == " Bon."
    assert thought_text(" Bon.") == " Bon."


class ByteSplittingService(FakeInferenceService):
    """Le double, avec un caractère (« Û ») coupé en deux tokens, dont chacun
    se détokenise seul en U+FFFD, comme un caractère rare chez Muse Glimmer."""

    def tokenize(self, text):
        tokens = []
        for piece in super().tokenize(text):
            word = self.detokenize([piece])
            if "Û" in word:
                left, right = word.split("Û", 1)
                tokens += [self._id(left + "\x00"), self._id("\x01" + right)]
            else:
                tokens.append(piece)
        return tokens

    def detokenize(self, tokens):
        text = super().detokenize(tokens)
        text = text.replace("\x00\x01", "Û")
        return text.replace("\x00", "\ufffd").replace("\x01", "")


def test_a_tick_between_the_bytes_of_a_character_shows_it_whole_afterwards():
    """Une frontière d'annotation tombe entre les deux tokens de « Û » : le
    caractère entier va à la portion qui suit, et une pensée ouverte sur la
    première moitié ne la montre pas encore."""
    service, builder = make_builder(ByteSplittingService())
    replica = make_replica()
    replica.add_silence(25)
    replica.add_annotation(AnnotationType.HAND_RAISE, "benjamin", ALL)
    replica.extend_silence(10)
    tokens = service.tokenize(" un Ûn")
    assert len(tokens) == 3
    told = Thought(0, 24, tokens, closed=True)
    text = seen(service, builder.transcript(replica, None, [told]))
    assert "[Zorro - pensée] un [Benjamin lève la main] Ûn [Silence" in text
    assert "\ufffd" not in text
    going = Thought(0, 24, tokens[:2])
    text = seen(service, builder.transcript(replica, Marker(0, 26), [going]))
    assert text.endswith("[Zorro - pensée] un [Benjamin lève la main]")
    assert "\ufffd" not in text


def test_with_the_end_setting_spaces_go_with_the_line_breaks_that_follow():
    """Muse Glimmer tokenise « Vous \n<agir> » en « Vous », «  \n », « <agir » :
    en `fin`, des espaces suivies de sauts de ligne forment un seul mot."""
    service, builder = make_builder(WeldingService(), newline="fin")
    for text in ("Vous \n<agir>", "oui ? \n\n[Silence", "fin  \nSuite"):
        assert builder.words(text) == service.tokenize(text), text
