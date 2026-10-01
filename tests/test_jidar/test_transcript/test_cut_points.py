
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


def test_space_after_punctuation_shares_the_punctuation_cut():
    # la coupure est APRÈS la virgule : l'espace qui suit partage la
    # position de la coupure de ponctuation (I.4, critères 1 et 2).
    assert [c.position for c in cut_points("mot, suiveur") if not c.secondary] == [4]


def test_space_before_punctuation_is_a_cut():
    # I.4, critère 2 : un espace sécable devant un caractère non espace est
    # un point de coupure — la ponctuation fait un tick isolé.
    assert [c.position for c in cut_points("Bonjour !") if not c.secondary] == [7]
    assert ticks("Bonjour !", Family.FULL) == ["B", "onj", "our", " !"]


def test_non_breaking_space_glues():
    # l'insécable n'est jamais un point de coupure : il soude (I.4, A.7).
    assert [c.position for c in cut_points("Bonjour\u00a0!") if not c.secondary] == []
    assert ticks("Bonjour\u00a0!", Family.FULL) == ["B", "onj", "our\u00a0!"]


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


def test_no_space_ticks():
    # A.18 : un tick est une unité de parole — jamais un espace seul, et
    # aucun tick ne finit par un espace : le son voyelle en début de mot se
    # coupe APRÈS l'espace, pas avant la lettre.
    phrases = [
        "oeil",
        "un",
        "il",
        "eau",
        "on",
        "avec",
        "l'oeil",
        "et l'oeil",
        "et 'aime",
        "aime oeil",
        "Je vois un oeil bleu.",
        "a\u00a0o",
        "mot\u00a0œil",
        "a \u00a0o",
        "a \u00a0 b",
        "a\u00a0 b",
    ]
    for text in phrases:
        for family in (Family.FULL, Family.RESTRICTED):
            result = ticks(text, family)
            assert " " not in result
            assert all(tick.strip(" \u00a0") != "" for tick in result)
            assert not any(tick[-1].isspace() for tick in result)
            assert "".join(result) == text


def test_aime_oeil_ticks():
    # A.18 : « oeil » se scinde en oe|il (un son /œ/), et la coupure avant
    # le son de début de mot est supprimée — l'espace est la coupure.
    assert ticks("aime oeil", Family.FULL) == ["aime", " oe", "il"]
    assert ticks("aime oeil", Family.RESTRICTED) == ["aime", " oeil"]


def test_non_breaking_space_glues_word_initial_vowel_sound():
    # A.7/A.18 : l'insécable (U+00A0) soude les caractères qu'il entoure —
    # le son voyelle en tête de mot précédé d'un insécable ne se coupe pas :
    # aucun tick ne finit par un espace (sécable ou insécable).
    assert ticks("a\u00a0o", Family.FULL) == ["a\u00a0o"]
    assert ticks("mot\u00a0œil", Family.FULL) == ["m", "ot\u00a0œ", "il"]
    assert ticks("mot\u00a0œil", Family.RESTRICTED) == ["mot\u00a0œil"]


def test_non_breaking_space_never_creates_space_ticks():
    # A.18 : jamais un tick composé d'espaces seuls, et jamais un tick qui
    # finit par un espace — les deux côtés d'un espace sécable (U+0020)
    # doivent être des caractères non espace, « espace » incluant l'insécable.
    assert ticks("a \u00a0o", Family.FULL) == ["a \u00a0o"]
    assert ticks("a \u00a0 b", Family.FULL) == ["a \u00a0 b"]
    assert ticks("a\u00a0 b", Family.FULL) == ["a\u00a0 b"]


def test_space_ticks_removed_only_for_secondary_cuts():
    # les points primaires (espaces sécables précédant un caractère non
    # espace) sont inchangés : l'espace reste le point de coupure de la
    # famille restreinte.
    points = cut_points("aime oeil")
    assert [c.position for c in points if not c.secondary] == [4]


def test_ticks_rejoin_to_original_text():
    text = "Tu arrives enfin, que fais-tu ?"
    assert "".join(ticks(text, Family.FULL)) == text
    assert "".join(ticks(text, Family.RESTRICTED)) == text
