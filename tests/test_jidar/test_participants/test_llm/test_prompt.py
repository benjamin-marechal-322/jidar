"""Construction des prompts, forme A (conception 7.3)."""

from jidar.inference import FAKE_SKELETON, FakeInferenceService
from jidar.participants.llm.actions import label, possible_actions
from jidar.participants.llm.prompt import PromptBuilder, Thought, table_line
from jidar.transcript import AnnotationType, EndCause, Marker

from .helpers import head, make_builder, make_replica, say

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
    assert service.detokenize(tokens) == (
        "[MJ Alice parle] Vous arrivez devant la porte. Que faites-vous ?\n[Silence 1,2 s]"
    )
    assert service.detokenize(builder.transcript(replica, Marker(1, 0))) == (
        "[MJ Alice parle] Vous arrivez devant la porte. Que faites-vous ?"
    )


def test_transcript_mid_word_is_tokenized_with_the_partial_word():
    service, builder = make_builder()
    replica = make_replica()
    say(replica, "alice", "Bonjour")
    event = replica.event(0)
    assert event.duration_ticks >= 2
    text = service.detokenize(builder.transcript(replica, Marker(0, 2)))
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
    transcript = builder.transcript(replica, Marker(1, 24))
    labels = ["Ne rien faire", "Prendre la parole"]
    tokens = builder.agir(transcript, "silence depuis 2,3 s", labels)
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
    tokens = builder.agir(builder.transcript(replica, Marker(1, 33)), "silence", labels, one)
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
    text = service.detokenize(builder.transcript(replica, None, [done]))
    assert text.endswith(
        "[Silence 2,3 s]\n[Zorro - pensée] Suis-je sûr qu'il est vide ? [Silence 1,0 s]"
    )


def test_an_open_thought_shows_its_tokens_up_to_the_marker():
    service, builder = make_builder()
    replica = alice_then_silence()
    going = thought(service, " Suis-je sûr qu'il est vide ?")
    text = service.detokenize(builder.transcript(replica, Marker(1, 26), [going]))
    assert text.endswith("[Silence 2,3 s]\n[Zorro - pensée] Suis-je sûr")


def test_an_annotation_during_a_thought_is_inserted_in_it():
    service, builder = make_builder()
    replica = make_replica()
    replica.add_silence(25)
    replica.add_annotation(AnnotationType.HAND_RAISE, "benjamin", ALL)
    replica.extend_silence(10)
    going = Thought(0, 24, service.tokenize(" un deux trois quatre"), closed=True)
    text = service.detokenize(builder.transcript(replica, None, [going]))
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
    text = service.detokenize(builder.transcript(replica, None, [going]))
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
    seen = service.detokenize(builder.transcript(replica, Marker(0, 26)))
    assert seen == "[Silence 2,5 s] [Benjamin lève la main]"
    causal = service.detokenize(builder.transcript(replica, Marker(0, 26), causal=True))
    assert causal == "[Silence 2,5 s]"
    after = service.detokenize(builder.transcript(replica, Marker(0, 27), causal=True))
    assert after == "[Silence 2,5 s] [Benjamin lève la main] [Silence 0,1 s]"


def test_two_thoughts_in_one_silence():
    service, builder = make_builder()
    replica = make_replica()
    replica.add_silence(15)
    first = Thought(0, 6, service.tokenize(" un deux"), closed=True)
    second = Thought(0, 11, service.tokenize(" trois quatre"), closed=True)
    text = service.detokenize(builder.transcript(replica, None, [first, second]))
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
    hands = builder.raised_hands(replica, marker, causal=True)
    tokens = builder.agir(builder.transcript(replica, marker, causal=True),
                          "silence depuis 3,2 s", labels, hands)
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
