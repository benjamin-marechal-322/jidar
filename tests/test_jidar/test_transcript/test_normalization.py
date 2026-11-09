from jidar.transcript.normalization import (
    DEFAULT_ABBREVIATION_MAP,
    DEFAULT_SYMBOL_MAP,
    FakeNumberConverter,
    normalize,
)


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


def test_abbreviations_expanded_before_a_space():
    # Spec I.4 : « M.⍽Dupont » (insécable) ou « M. Dupont » → « Monsieur
    # Dupont » — l'espace qui suit l'abréviation devient sécable.
    assert normalize("M.\u00a0Dupont arrive.") == "Monsieur Dupont arrive."
    assert normalize("Bonjour M. Dupont") == "Bonjour Monsieur Dupont"
    assert normalize("Mme Dupont et MM. Martin") == "Madame Dupont et Messieurs Martin"
    assert normalize("Mlles Durand") == "Mesdemoiselles Durand"


def test_abbreviations_only_at_word_start_and_before_a_space():
    # pas en fin de texte (rien ne dit que c'est une abréviation), ni au
    # milieu d'un mot.
    assert normalize("J'ai vu M.") == "J'ai vu M."
    assert normalize("TOM. Dupont") == "TOM. Dupont"
    assert normalize("Mmexy") == "Mmexy"


def test_abbreviation_map_is_configurable():
    assert normalize("Dr Watson", abbreviation_map={"Dr": "Docteur"}) == "Docteur Watson"
    assert normalize("M. Dupont", abbreviation_map={}) == "M. Dupont"
    assert DEFAULT_ABBREVIATION_MAP["M."] == "Monsieur"
