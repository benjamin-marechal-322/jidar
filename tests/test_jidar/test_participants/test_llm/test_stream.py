"""La génération continue de la parole et de la pensée (conception 7.4) : la
réserve, la continuation depuis le prompt de départ, son abandon quand le
contexte change, les ticks d'un caractère en plusieurs tokens."""

import dataclasses
import logging
import random
import re

import pytest

from jidar.inference import CancelToken, FakeInferenceService
from jidar.participants.llm.participant import LlmParticipant
from jidar.participants.llm.stream import TokenTexts
from jidar.protocol import ReplicaOperationKind
from jidar.transcript import AnnotationType, Marker

from .helpers import make_participants
from .test_participant import (  # noqa: F401
    WITH_NEWLINE,
    block_after_generate,
    cancel_when_blocked,
    choose,
    feed,
    sheet,
    silence,
    take_floor,
)

Kind = ReplicaOperationKind
ALL = frozenset({"alice", "benjamin", "zorro"})

#: Des tokens de trois caractères au plus, plus l'espace qui précède : ils
#: coupent les mots (« fait » : « fai », « t »).
_SYLLABLE = re.compile(r"\n| ?[^ \n]{1,3}")


class SyllableService(FakeInferenceService):
    """Le double, dont les générations coupent les mots en tokens."""

    def split(self, produced):
        return _SYLLABLE.findall(produced)


class BlankService(FakeInferenceService):
    """Le double, dont les générations rendent un token par caractère."""

    def split(self, produced):
        return list(produced)


class WeldingService(FakeInferenceService):
    """Le double, dont les générations soudent le saut de ligne à la
    ponctuation qui le précède (« .\\n »), comme Muse Glimmer."""

    def split(self, produced):
        return re.findall(r" ?\w+|[^\w ]+\n*", produced)


class ByteService(FakeInferenceService):
    """Le double, dont les générations écrivent l'espace fine (U+202F) en trois
    tokens d'octets, comme Gemma ; un octet seul se détokenise en U+FFFD."""

    BYTES = ("<E2>", "<80>", "<AF>")

    def split(self, produced):
        pieces = []
        for piece in super().split(produced):
            head, *tails = piece.split(" ")
            pieces += [head] if head else []
            for tail in tails:
                pieces += [*self.BYTES, *([tail] if tail else [])]
        return pieces

    def tokenize(self, text):
        self.tokenized.append(text)
        return [self._id(piece) for piece in self.split(text)]

    def detokenize(self, tokens):
        text = super().detokenize(tokens).replace("".join(self.BYTES), " ")
        for byte in self.BYTES:
            text = text.replace(byte, "�")
        return text


def make(service, sheet):  # noqa: F811
    return LlmParticipant("zorro", make_participants(), service, sheet, "Profil.",
                          rng=random.Random(0))


def speaker(sheet, answer, service_class=SyllableService):  # noqa: F811
    """Zorro a pris la parole ; le modèle répond `answer` (fin de tour au bout)."""
    service = service_class(generator=lambda text: (answer, True))
    participant = make(service, sheet)
    silence(participant, 10)
    take_floor(participant)
    return service, participant


def said(participant, segment):
    """Ce que le moteur envoie à la copie de Zorro : son segment."""
    feed(participant, Kind.EXTEND_LOCUTION, segment.text, (len(segment.text),))


def valid(participant, stream):
    """Le flux vaut-il encore pour la copie du participant ?"""
    return stream is not None and stream.version == participant._version


def generations(service):
    return [c.texts[0] for c in service.calls if c.kind == "generate"]


# --- parole -------------------------------------------------------------------


def test_a_long_word_is_never_regenerated(sheet):  # noqa: F811
    """N = 4 : le premier segment s'arrête avant « anti… », qui reste en
    réserve ; la génération suivante continue la première (son prompt, puis
    les tokens bruts) au lieu de régénérer le mot."""
    service, participant = speaker(sheet, " Il fait anticonstitutionnellement beau.")
    first = participant.generate()
    assert (first.text, first.final) == ("Il fait", False)
    said(participant, first)
    second = participant.generate()
    assert (second.text, second.final) == (" anticonstitutionnellement beau.", True)
    prompts = generations(service)
    assert prompts[1] == prompts[0] + " Il fait ant"
    assert prompts[2] == prompts[1] + "iconstitutio"


def test_an_annotation_restarts_from_the_locution_as_written(sheet):  # noqa: F811
    """Une main levée après le premier segment : la génération repart d'un
    prompt nouveau, sur la locution telle qu'inscrite, la réserve jetée."""
    service, participant = speaker(sheet, " Il fait anticonstitutionnellement beau.")
    said(participant, participant.generate())
    feed(participant, Kind.ADD_ANNOTATION, AnnotationType.HAND_RAISE, "benjamin", ALL,
         None, None)
    service.generator = lambda text: (" Oui, Benjamin ?", True)
    segment = participant.generate()
    assert (segment.text, segment.final) == (" Oui,", False)
    last = generations(service)[-1]
    assert "[Zorro parle] Il fait [Benjamin lève la main]" in last  # au transcript
    assert last.endswith("[Zorro parle] Il fait")  # pré-rempli, sans la réserve « ant »


def test_a_truncation_restarts_from_the_locution_as_written(sheet):  # noqa: F811
    service, participant = speaker(sheet, " Il fait anticonstitutionnellement beau.")
    said(participant, participant.generate())
    feed(participant, Kind.TRUNCATE, Marker(1, 1))
    feed(participant, Kind.EXTEND_LOCUTION, "Il", (2,))
    participant.generate()
    assert generations(service)[-1].endswith("[Zorro parle] Il")


def test_a_cancelled_generation_keeps_the_reserve_as_it_was(sheet):  # noqa: F811
    """La demande annulée a prolongé le flux avant d'attendre : il revient à son
    état d'entrée, et la génération suivante continue comme si de rien."""
    service, participant = speaker(sheet, " Il fait anticonstitutionnellement beau.")
    said(participant, participant.generate())
    before = generations(service)[0] + " Il fait ant"
    block_after_generate(service)
    outcome = cancel_when_blocked(service, participant, lambda: participant.generate(3), 3)
    assert outcome == ["annulé"]
    service.generate = FakeInferenceService.generate.__get__(service)
    count = len(generations(service))
    segment = participant.generate()
    assert segment.text == " anticonstitutionnellement beau."
    assert generations(service)[count] == before


def test_the_stream_does_not_depend_on_how_the_segment_is_inscribed(sheet):  # noqa: F811
    """Le moteur inscrit le segment en deux fois : c'est toujours le texte de
    la locution de Zorro, la génération continue."""
    service, participant = speaker(sheet, " Il fait anticonstitutionnellement beau.")
    participant.generate()
    feed(participant, Kind.EXTEND_LOCUTION, "Il", (2,))
    feed(participant, Kind.EXTEND_LOCUTION, " fait", (5,))
    participant.generate()
    first, second, *_ = generations(service)
    assert second == first + " Il fait ant"


def test_an_unseen_annotation_keeps_the_speech_stream(sheet):  # noqa: F811
    service, participant = speaker(sheet, " Il fait anticonstitutionnellement beau.")
    said(participant, participant.generate())
    feed(participant, Kind.ADD_ANNOTATION, AnnotationType.ASIDE_REQUEST, "benjamin",
         frozenset({"alice", "benjamin"}), None, None)
    participant.generate()
    first, second, *_ = generations(service)
    assert second == first + " Il fait ant"


def test_any_other_operation_restarts_the_stream(sheet):  # noqa: F811
    """Liste blanche : une troncature qui ne retire rien suffit à repartir du
    texte inscrit."""
    service, participant = speaker(sheet, " Il fait anticonstitutionnellement beau.")
    said(participant, participant.generate())
    end = participant.replica.event(1).duration_ticks
    feed(participant, Kind.TRUNCATE, Marker(1, end))
    participant.generate()
    assert generations(service)[1].endswith("[Zorro parle] Il fait")


def test_a_reserve_without_word_end_ends_the_locution(sheet, caplog):  # noqa: F811
    """Sans fin de mot, la réserve grossit d'une génération à l'autre ; à
    `facteur_reserve` fois N tokens, la locution s'arrête."""
    sheet = dataclasses.replace(sheet, reserve_factor=3)
    service, participant = speaker(sheet, " " + "x" * 200)
    with caplog.at_level(logging.WARNING):
        segment = participant.generate()
    assert (segment.text, segment.final) == ("", True)
    assert len(generations(service)) == 3
    assert "pas de fin de mot" in caplog.text


def test_blanks_alone_end_the_locution(sheet):  # noqa: F811
    """Des blancs seuls sont repris à mesure (ce sont des fins de mot) : la
    réserve reste vide, mais l'appel ne génère pas plus de `facteur_reserve`
    fois N tokens sans mot."""
    service, participant = speaker(sheet, " " * 500, BlankService)
    service.generator = lambda text: (" " * 500, False)
    segment = participant.generate()
    assert (segment.text, segment.final) == ("", True)
    assert len(generations(service)) == 8


def test_a_continuation_is_not_forced_to_start_with_a_space(sheet):  # noqa: F811
    """La contrainte d'une génération nouvelle impose l'espace de tête ; une
    continuation reprend en plein mot (le double vérifie la contrainte)."""
    service, participant = speaker(sheet, " Il fait anticonstitutionnellement beau.")
    said(participant, participant.generate())
    participant.generate()  # « iconstitutionnel… » : sans espace de tête


def test_a_line_break_in_the_reserve_ends_the_locution(sheet):  # noqa: F811
    sheet = dataclasses.replace(sheet, constraint=WITH_NEWLINE)
    service, participant = speaker(sheet, " Il fait beau\nSuite")
    segment = participant.generate()
    assert (segment.text, segment.final) == ("Il fait", False)
    said(participant, segment)
    segment = participant.generate()
    assert (segment.text, segment.final) == (" beau", True)


# --- pensée -------------------------------------------------------------------


def thinker(sheet, answer, service_class=SyllableService, end=False):  # noqa: F811
    """Zorro se met à penser à 0,2 s de silence ; le modèle pense `answer`."""
    service = service_class(scorer=choose([("[Silence 0,2 s]", "4")]),
                            generator=lambda text: (answer, end))
    return service, make(service, sheet)


def texts(service, thought):
    return [service.detokenize(tick) for tick in thought.ticks]


def test_a_thought_goes_on_inside_a_word_across_lots(sheet):  # noqa: F811
    service, participant = thinker(sheet, " Il fait beau ici et là, oui.")
    silence(participant, 20)
    participant.ask(0, 1, 6)
    (thought,) = participant.thoughts
    assert texts(service, thought) == [" Il", " fai", "t"]  # « bea » en réserve
    participant.ask(0, 6, 9)
    assert texts(service, thought)[3:] == [" bea", "u", " ici", " et"]
    first, second = generations(service)
    assert second == first + " Il fait bea"


def test_a_character_in_several_tokens_is_one_tick(sheet):  # noqa: F811
    """L'espace fine en trois tokens d'octets ne compte qu'un tick ; un
    caractère inachevé au bout d'une génération est régénéré entier."""
    service, participant = thinker(sheet, " Et maintenant ? Je pense.", ByteService,
                                   end=True)
    silence(participant, 20)
    participant.ask(0, 1, 12)
    (thought,) = participant.thoughts
    assert texts(service, thought) == [
        " Et", " maintenant", " ", "?", " Je", " pense."]
    assert thought.ticks[2] == tuple(service._id(b) for b in ByteService.BYTES)
    assert (thought.stop, thought.closed) == (9, True)
    assert participant.thought_text(thought) == " Et maintenant ? Je pense."
    assert not any("�" in text for text in generations(service))


def ahead(sheet):  # noqa: F811
    """Une pensée en avance sur le silence : 8 tokens par génération, sept
    ticks repris (« Il fait beau ici et »), le silence n'en a que cinq."""
    sheet = dataclasses.replace(sheet, thought_tokens=8)
    service, participant = thinker(sheet, " Il fait beau ici et là, oui.")
    silence(participant, 4)
    participant.ask(0, 1, 5)
    (thought,) = participant.thoughts
    assert (thought.start, thought.stop) == (3, 10)
    return service, participant, thought


def test_an_annotation_cuts_the_thought_at_the_end_of_its_word(sheet):  # noqa: F811
    """Benjamin lève la main à la frontière 5, au milieu de « fait » : la
    pensée garde « fait » entier, la suite est jetée puis régénérée depuis un
    prompt nouveau, l'annotation à la fin du mot."""
    service, participant, thought = ahead(sheet)
    feed(participant, Kind.ADD_ANNOTATION, AnnotationType.HAND_RAISE, "benjamin", ALL,
         None, None)
    assert (texts(service, thought), thought.closed) == ([" Il", " fai", "t"], False)
    assert not valid(participant, thought.stream)
    feed(participant, Kind.EXTEND_SILENCE, 10)
    service.generator = lambda text: (" Benjamin veut parler.", True)
    participant.ask(0, 5, 10)
    last = generations(service)[-1]
    assert "[Zorro - pensée] Il fait [Benjamin lève la main]" in last  # au transcript
    assert last.endswith("[Zorro - pensée] Il fait")  # pré-rempli
    assert texts(service, thought)[3:5] == [" Ben", "jam"]


def test_an_unseen_annotation_leaves_the_thought_as_it_is(sheet):  # noqa: F811
    """Une demande d'aparté de Benjamin à Alice, puis son retrait : Zorro ne
    perçoit ni l'une ni l'autre."""
    service, participant, thought = ahead(sheet)
    feed(participant, Kind.ADD_ANNOTATION, AnnotationType.ASIDE_REQUEST, "benjamin",
         frozenset({"alice", "benjamin"}), None, None)
    feed(participant, Kind.REMOVE_ANNOTATION, AnnotationType.ASIDE_REQUEST, "benjamin")
    assert len(thought.ticks) == 7 and valid(participant, thought.stream)


def test_a_seen_annotation_removed_cuts_the_thought(sheet):  # noqa: F811
    service, participant, thought = ahead(sheet)
    feed(participant, Kind.ADD_ANNOTATION, AnnotationType.HAND_RAISE, "benjamin", ALL,
         None, None)
    thought.ticks += [(service._id(" x"),)] * 4  # comme si la pensée avait repris
    feed(participant, Kind.REMOVE_ANNOTATION, AnnotationType.HAND_RAISE, "benjamin")
    assert texts(service, thought) == [" Il", " fai", "t"]


@pytest.mark.parametrize("service_class", [WeldingService, SyllableService])
def test_the_line_break_never_enters_the_thought(sheet, service_class):  # noqa: F811
    """« Bon.\\n », que le tokeniseur soude (« .\\n ») ou non (« . », « \\n ») : la
    pensée a les mêmes ticks, sans le saut de ligne. Une troncature au milieu
    de « Bon. » la coupe à la fin du mot et la rouvre : sa suite sera
    régénérée."""
    sheet = dataclasses.replace(sheet, constraint=WITH_NEWLINE)
    service, participant = thinker(sheet, " Bon.\n Suite", service_class)
    silence(participant, 20)
    participant.ask(0, 1, 9)
    (thought,) = participant.thoughts
    assert (texts(service, thought), thought.closed) == ([" Bon", "."], True)
    feed(participant, Kind.TRUNCATE, Marker(0, 4))
    assert (texts(service, thought), thought.closed) == ([" Bon", "."], False)


def test_an_annotation_ahead_of_the_thought_stops_its_stream_there(sheet):  # noqa: F811
    """Benjamin lève la main à la frontière 8, plus loin dans le silence que la
    pensée (6) : la génération, partie de 6, ne la voit pas ; arrivée à 8, la
    pensée s'arrête à la fin de son mot et repart, la main levée au prompt."""
    def generator(text):
        if "lève la main" in text:
            return " Ah, Benjamin.", True
        if text.endswith("Il fait"):
            return " beau ici et là, oui.", False
        return " Il fait beau ici et là, oui.", False

    service, participant = thinker(sheet, "")
    service.generator = generator
    silence(participant, 20)
    participant.ask(0, 1, 6)
    (thought,) = participant.thoughts
    feed(participant, Kind.TRUNCATE, Marker(0, 8))
    feed(participant, Kind.ADD_ANNOTATION, AnnotationType.HAND_RAISE, "benjamin", ALL,
         None, None)
    feed(participant, Kind.EXTEND_SILENCE, 12)
    participant.ask(0, 6, 12)
    assert any("[Zorro - pensée] Il fait beau [Benjamin lève la main]" in text
               for text in generations(service))
    assert participant.thought_text(thought) == " Il fait beau Ah, Benjamin."


def test_the_end_of_the_silence_ends_the_thought_there(sheet):  # noqa: F811
    """Benjamin prend la parole à la fin du silence : ce que la pensée avait
    d'avance n'a pas lieu (spec III.4)."""
    service, participant, thought = ahead(sheet)
    take_floor(participant, "benjamin")
    assert texts(service, thought) == [" Il", " fai"]
    assert thought.closed


def test_a_thought_without_word_end_in_its_reserve_ends(sheet, caplog):  # noqa: F811
    sheet = dataclasses.replace(sheet, reserve_factor=1)
    service, participant = thinker(sheet, " " + "x" * 200)
    silence(participant, 20)
    with caplog.at_level(logging.WARNING):
        participant.ask(0, 1, 9)
    assert participant.thoughts == []
    assert "pas de fin de mot" in caplog.text


def test_a_cancelled_lot_restores_the_thought_stream(sheet):  # noqa: F811
    service, participant = thinker(sheet, " Il fait beau ici et là, oui.")
    silence(participant, 20)
    participant.ask(0, 1, 6)
    (thought,) = participant.thoughts
    stream = thought.stream.copy()
    block_after_generate(service)
    outcome = cancel_when_blocked(
        service, participant, lambda: participant.ask(0, 6, 9, request_id=2), 2)
    assert outcome == ["annulé"]
    assert (thought.stream.raw, thought.stream.taken) == (stream.raw, stream.taken)


#: Un jeu de caractères qui permet l'espace fine.
FINE = "[A-Za-z ?.\u202f]*"


def spied(service):
    """Les contraintes et tailles des générations, dans l'ordre."""
    seen = []
    generate = service.generate

    def spy(context, suffix, size, sampling, constraint, *rest):
        seen.append((constraint, size))
        return generate(context, suffix, size, sampling, constraint, *rest)

    service.generate = spy
    return seen


def test_a_character_cut_off_restarts_from_its_family(sheet):  # noqa: F811
    """La première génération finit sur deux octets de l'espace fine : ils sont
    retirés, et la suivante commence obligatoirement par un caractère qui
    commence par ces octets — l'espace fine, seule de sa famille dans le jeu —,
    en demandant de quoi l'écrire entier."""
    sheet = dataclasses.replace(sheet, constraint=FINE)
    service, participant = thinker(sheet, " Et maintenant\u202f? Je pense.", ByteService,
                                   end=True)
    seen = spied(service)
    silence(participant, 20)
    participant.ask(0, 1, 12)
    (thought,) = participant.thoughts
    assert participant.thought_text(thought) == " Et maintenant\u202f? Je pense."
    assert seen[0] == (f"( {FINE})?", 4)
    assert seen[1] == (f"[\u202f]({FINE})", 4)
    assert seen[2] == (FINE, 4)


def test_a_one_token_generation_still_writes_a_character_in_bytes(sheet):  # noqa: F811
    """Une génération d'un seul token : un caractère en trois octets s'écrit
    quand même, d'un coup, dans une génération plus longue ; la pensée avance
    d'un tick par token, l'espace fine en un tick."""
    sheet = dataclasses.replace(sheet, constraint=FINE, thought_tokens=1)
    service, participant = thinker(sheet, " Et maintenant\u202f? Je pense.", ByteService,
                                   end=True)
    seen = spied(service)
    silence(participant, 20)
    participant.ask(0, 1, 12)
    (thought,) = participant.thoughts
    assert texts(service, thought) == [" Et", " maintenant", "\u202f", "?", " Je", " pense."]
    assert (f"[\u202f]({FINE})", 4) in seen
    assert len(seen) < 12


def test_a_family_is_found_with_a_leading_space_too():
    """Muse Glimmer soude l'espace au premier octet (« Û » après une espace :
    deux tokens) : la famille garde l'espace devant."""

    class Welded(FakeInferenceService):
        def tokenize(self, text):
            out = []
            for piece in re.findall(r" ?\u00db|.", text):
                if piece.endswith("\u00db"):
                    out += [self._id(piece[:-1] + "<C3>"), self._id("<9B>")]
                else:
                    out.append(self._id(piece))
            return out

    service = Welded()
    texts = TokenTexts(service)
    lead = (service._id(" <C3>"),)
    assert texts.family(lead, "[a-z\u00db ]*") == " [\u00db]"
    assert texts.family(lead, "[a-z ]*") is None


def test_a_segment_not_inscribed_restarts_the_stream(sheet):  # noqa: F811
    """Le moteur n'inscrit pas le segment rendu (réponse ignorée) et en
    redemande un : le flux, qui croit « Il fait » écrit, ne vaut plus."""
    service, participant = speaker(sheet, " Il fait anticonstitutionnellement beau.")
    participant.generate()
    participant.generate()
    first, second, *_ = generations(service)
    assert second == first


def test_an_operation_during_a_generation_invalidates_its_stream(sheet):  # noqa: F811
    """Une main levée appliquée pendant la génération : le segment a été généré
    sans elle, son flux ne vaut pas pour la copie qui la contient."""
    service, participant = speaker(sheet, " Il fait anticonstitutionnellement beau.")
    answer = service.generator

    def generator(text):
        if len(generations(service)) == 1:
            feed(participant, Kind.ADD_ANNOTATION, AnnotationType.HAND_RAISE, "benjamin",
                 ALL, None, None)
        return answer(text)

    service.generator = generator
    said(participant, participant.generate())
    participant.generate()
    assert "[Benjamin lève la main]" in generations(service)[1]


def test_the_silence_going_on_keeps_the_thought_stream(sheet):  # noqa: F811
    service, participant = thinker(sheet, " Il fait beau ici et là, oui.")
    silence(participant, 4)
    participant.ask(0, 1, 5)
    feed(participant, Kind.EXTEND_SILENCE, 10)
    participant.ask(0, 5, 12)
    first, second, *_ = generations(service)
    assert second == first + " Il fait bea"


def test_a_failed_generation_keeps_the_bytes_to_complete(sheet):  # noqa: F811
    """Une erreur du service pendant la génération qui doit finir le caractère :
    le flux garde ses octets en suspens, la suivante finit le caractère."""
    from jidar.participants.llm.stream import Stream, extend

    sheet = dataclasses.replace(sheet, constraint=FINE)
    service = ByteService(generator=lambda text: (" Et maintenant\u202f? Je pense.", True))
    texts = TokenTexts(service)
    stream = Stream((), service.tokenize(" Et maintenant"))
    stream.lead = tuple(service._id(b) for b in ByteService.BYTES[:1])
    generate = service.generate

    def failing(*args):
        raise RuntimeError("serveur indisponible")

    service.generate = failing
    with pytest.raises(RuntimeError):
        extend(service, texts, stream, 1, None, FINE, None, None)
    assert stream.lead == (service._id("<E2>"),)
    service.generate = generate
    extend(service, texts, stream, 1, None, FINE, None, CancelToken())
    assert service.detokenize(stream.raw).startswith(" Et maintenant\u202f")


def test_a_final_generation_drops_an_unfinished_character(sheet):  # noqa: F811
    """Un flux qui finit sur des octets en suspens ne sera pas prolongé : ils
    sont retirés, le texte n'a pas de caractère invalide."""
    from jidar.participants.llm.stream import Stream, extend, take

    service = ByteService(generator=lambda text: (" Et maintenant\u202f", True))
    service.split = lambda produced: [" Et", " maintenant", "<E2>", "<80>"]
    texts = TokenTexts(service)
    stream = Stream(())
    extend(service, texts, stream, 8, None, FINE, None, CancelToken())
    tokens, final = take(texts, stream)
    assert final and "\ufffd" not in service.detokenize(tokens)


def test_a_family_with_two_prefixes():
    """Un octet qui commence un caractère seul ou après une espace : les deux
    formes sont permises."""

    class Both(FakeInferenceService):
        def tokenize(self, text):
            if text == "\u00db":
                return [self._id("<C3>"), self._id("<9B>")]
            if text == " \u00db":
                return [self._id("<C3>"), self._id("<9B>")]  # l'espace soudée est perdue ici
            return [self._id(text)]

    service = Both()
    texts = TokenTexts(service)
    assert texts.family((service._id("<C3>"),), "[a\u00db ]*") == "([\u00db]| [\u00db])"


def test_no_discrete_action_inside_a_word_of_the_thought(sheet):  # noqa: F811
    """« Il fai|t » : à la frontière au milieu de « fait », Zorro ne peut ni
    lever la main ni demander un aparté ; entre deux mots, il le peut."""
    from jidar.participants.llm.actions import LlmAction

    service, participant = thinker(sheet, " Il fait beau ici et là, oui.")
    silence(participant, 20)
    participant.ask(0, 1, 6)
    (thought,) = participant.thoughts
    assert texts(service, thought) == [" Il", " fai", "t"]
    _, inside = participant.question(0, 5)  # après « fai »
    _, between = participant.question(0, 6)  # après « fait »
    assert LlmAction.RAISE_HAND not in inside and LlmAction.REQUEST_ASIDE not in inside
    assert LlmAction.STOP_THINKING in inside
    assert LlmAction.RAISE_HAND in between and LlmAction.REQUEST_ASIDE in between


@pytest.mark.parametrize("service_class", [WeldingService, SyllableService])
def test_the_line_break_never_enters_the_locution(sheet, service_class):  # noqa: F811
    """Le saut de ligne finit la locution sans en faire partie, que le
    tokeniseur le soude au point (« .\\n ») ou non : le segment rendu garde le
    point, pas le saut de ligne."""
    sheet = dataclasses.replace(sheet, constraint=WITH_NEWLINE, segment_tokens=16)
    service, participant = speaker(sheet, " Bon.\n Suite", service_class)
    segment = participant.generate()
    assert (segment.text, segment.final) == ("Bon.", True)
