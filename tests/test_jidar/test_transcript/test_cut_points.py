
from jidar.transcript.cut_points import Family, cut_points, ticks


def test_spec_example_jaime_les_chatons():
    # exemple de la spec I.4, corrigé (amendement) : 7 ticks, coupure dans « les ».
    assert ticks("J'aime les chatons", Family.FULL) == [
        "J",
        "'aime",
        " l",
        "es",
        " ch",
        "at",
        "ons",
    ]


def test_restricted_family_of_spec_example():
    assert ticks("J'aime les chatons", Family.RESTRICTED) == ["J'aime", " les", " chatons"]


def test_full_family_contains_restricted_family():
    text = "Vraiment ?! Oui."
    restricted = set(cut_points(text, Family.RESTRICTED))
    full = set(cut_points(text, Family.FULL))
    assert restricted <= full


def test_punctuation_run_single_cut_after_last():
    # « ??? » : une seule coupure, après le dernier ? (critère 1 de la spec).
    text = "Vraiment??? Oui"
    assert cut_points(text, Family.RESTRICTED) == [11]


def test_punctuation_combination():
    text = "Arrête?! Non."
    restricted = cut_points(text, Family.RESTRICTED)
    assert restricted == [8]  # après « ! » (fin de la suite), pas après « ? »
    assert cut_points(text, Family.FULL) == [3, 8, 10]


def test_punctuation_at_end_of_text_is_not_a_cut():
    text = "Non."
    assert cut_points(text, Family.RESTRICTED) == []


def test_space_before_word():
    text = "mot suiveur"
    assert cut_points(text, Family.RESTRICTED) == [3]


def test_space_before_punctuation_is_not_a_cut():
    text = "mot, suiveur"
    assert cut_points(text, Family.RESTRICTED) == [4]  # la coupure est APRÈS la virgule


def test_space_before_apostrophe_word():
    text = "et j'aime"
    assert cut_points(text, Family.RESTRICTED) == [2]
    # famille complète : la coupure avant la voyelle sonique recule devant l'apostrophe
    assert cut_points(text, Family.FULL) == [2, 4]


def test_word_initial_vowel_sound_is_cut_mid_text():
    assert ticks("écho") == ["éch", "o"]


def test_word_initial_vowel_sound_at_text_start_produces_no_empty_tick():
    assert ticks("écho les") == ["éch", "o", " l", "es"]


def test_short_words():
    assert ticks("les") == ["l", "es"]
    assert ticks("on") == ["on"]


def test_no_empty_ticks():
    for text in ("", "a", "a b", "a!!b", "J'aime les chatons"):
        result = ticks(text, Family.FULL)
        assert all(tick != "" for tick in result)
        assert "".join(result) == text


def test_ticks_rejoin_to_original_text():
    text = "Tu arrives enfin, que fais-tu ?"
    assert "".join(ticks(text, Family.FULL)) == text
    assert "".join(ticks(text, Family.RESTRICTED)) == text
