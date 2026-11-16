from jidar.transcript.cut_points import ticks
from jidar.transcript.normalization import (
    DEFAULT_SYMBOL_MAP,
    FakeNumberConverter,
    normalize,
    normalize_chunk,
)


class SpyConverter:
    """Un convertisseur qui note le contexte reçu pour chaque nombre."""

    def __init__(self):
        self.contexts = []

    def convert(self, number: str, context: str) -> str:
        self.contexts.append(context)
        return "N"


def test_double_spaces_removed():
    assert normalize("a   b  c") == "a b c"


def test_typographic_apostrophes_normalized():
    assert normalize("J\u2019aime") == "J'aime"
    assert normalize("J\u02bCaime") == "J'aime"


def test_symbols_written_out():
    assert normalize("5 €") == "5 euro"
    assert normalize("α = β") == "alpha égal bêta"
    assert normalize("10°") == "10 degrés"


def test_symbols_longest_first():
    assert normalize("a+b") == "a plus b"


def test_numbers_without_converter_are_untouched():
    assert normalize("année 1853") == "année 1853"


def test_numbers_with_fake_converter_digit_by_digit():
    result = normalize("année 1853", number_converter=FakeNumberConverter())
    assert result == "année un huit cinq trois"


def test_decimal_number_converted_as_one_span():
    assert normalize("3,5 et 2", number_converter=FakeNumberConverter()) == "trois cinq et deux"


def test_symbol_and_number_combined():
    assert normalize("100%", number_converter=FakeNumberConverter()) == "un zéro zéro pour cent"


def test_surrounding_whitespace_stripped():
    assert normalize("  bonjour  ") == "bonjour"


def test_non_breaking_space_preserved():
    # conception 2.3 : l'insécable est préservé en interne (il soude les caractères
    # qu'il entoure), retiré aux bordures comme tout espace de bordure.
    assert normalize("Bonjour\u00a0!") == "Bonjour\u00a0!"
    assert normalize(" a \xa0b ") == "a \xa0b"


def test_symbol_map_is_configurable():
    custom = {"€": "euro ancien"}
    assert normalize("5 €", symbol_map=custom) == "5 euro ancien"
    assert "€" in DEFAULT_SYMBOL_MAP


def test_abbreviations_are_left_as_written():
    # Une locution arrive par morceaux : on ne peut pas savoir ce qui suit
    # « M. ». C'est au participant d'écrire « Monsieur » en toutes lettres.
    assert normalize("Bonjour M. Dupont") == "Bonjour M. Dupont"


def test_number_context_stops_at_the_number():
    # spec I.4 : la conversion d'un nombre ne dépend que du texte qui le
    # précède, jamais du texte qui le suit ; les nombres déjà convertis
    # figurent convertis dans le contexte.
    spy = SpyConverter()
    assert normalize("J'ai 21 pommes et 3 poires", number_converter=spy) == (
        "J'ai N pommes et N poires"
    )
    assert spy.contexts == ["J'ai 21", "J'ai N pommes et 3"]


def test_number_context_of_a_chunk_starts_with_the_preceding_text():
    spy = SpyConverter()
    chunk = normalize_chunk(" et 3 poires !", number_converter=spy, context="J'ai N pommes")
    assert chunk == "et N poires !"
    assert spy.contexts == ["J'ai N pommes et 3"]


def test_decomposed_text_is_recomposed():
    # un « é » écrit e + accent combinant (certains copier-coller) redevient
    # une seule lettre : sinon l'accent, qui n'est pas une lettre, couperait
    # le mot en deux.
    assert normalize("cre\u0301ancier") == "créancier"
    assert ticks(normalize("cre\u0301ancier")) == ["cr", "é", "anc", "i", "er"]
