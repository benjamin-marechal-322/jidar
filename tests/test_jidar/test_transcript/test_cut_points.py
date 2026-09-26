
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
    # la famille restreinte est exactement l'ensemble des points primaires
    text = "Vraiment ?! Oui."
    points = cut_points(text)
    restricted = {c.position for c in points if not c.secondary}
    full = {c.position for c in points}
    assert restricted <= full


def test_punctuation_run_single_cut_after_last():
    # « ??? » : une seule coupure, après le dernier ? (critère 1 de la spec).
    text = "Vraiment??? Oui"
    assert [c.position for c in cut_points(text) if not c.secondary] == [11]


def test_punctuation_combination():
    text = "Arrête?! Non."
    points = cut_points(text)
    # après « ! » (fin de la suite), pas après « ? » ; 3 et 10 sont secondaires
    assert [c.position for c in points if not c.secondary] == [8]
    assert [c.position for c in points] == [3, 8, 10]


def test_punctuation_at_end_of_text_is_not_a_cut():
    # un point final ne génère pas de point de coupure primaire : seul reste
    # le son nasal « on » (secondaire)
    assert [c for c in cut_points("Non.") if not c.secondary] == []


def test_space_before_word():
    assert [c.position for c in cut_points("mot suiveur") if not c.secondary] == [3]


def test_space_before_punctuation_is_not_a_cut():
    # la coupure est APRÈS la virgule
    assert [c.position for c in cut_points("mot, suiveur") if not c.secondary] == [4]


def test_space_before_apostrophe_word():
    points = cut_points("et j'aime")
    assert [c.position for c in points if not c.secondary] == [2]
    # la coupure avant la voyelle sonique recule devant l'apostrophe, en secondaire
    assert [c.position for c in points] == [2, 4]
    assert [c for c in points if c.position == 4][0].secondary is True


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
