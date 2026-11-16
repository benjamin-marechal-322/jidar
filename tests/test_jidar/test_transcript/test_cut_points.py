from jidar.transcript.cut_points import Family, cut_points, ticks


def test_spec_example_jaime_les_chatons():
    # exemple de la spec I.4 : 7 ticks, coupure dans « les ».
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
    points = cut_points(text)
    restricted = {c.position for c in points if not c.secondary}
    full = {c.position for c in points}
    assert restricted <= full


def test_punctuation_run_is_not_a_cut():
    # « ??? » collé au mot : aucune coupure dans la ponctuation — la seule
    # frontière entre groupes est l'espace sécable (spec I.4, critère 1).
    text = "Vraiment??? Oui"
    assert [c.position for c in cut_points(text) if not c.secondary] == [11]
    assert ticks(text) == ["Vr", "aim", "ent???", " Ou", "i"]


def test_punctuation_combination():
    text = "Arrête?! Non."
    points = cut_points(text)
    # la frontière entre groupes est l'espace (8) ; 3 et 10 sont des sons
    # voyelles (secondaires)
    assert [c.position for c in points if not c.secondary] == [8]
    assert [c.position for c in points] == [3, 8, 10]


def test_punctuation_at_end_of_text_is_not_a_cut():
    # un point final ne génère pas de point de coupure primaire : seul reste
    # le son nasal « on » (secondaire)
    assert [c for c in cut_points("Non.") if not c.secondary] == []


def test_space_before_word():
    assert [c.position for c in cut_points("mot suiveur") if not c.secondary] == [3]


def test_space_after_punctuation_is_the_cut():
    # la virgule reste avec son mot ; la coupure est l'espace qui suit.
    assert [c.position for c in cut_points("mot, suiveur") if not c.secondary] == [4]


def test_space_before_punctuation_is_a_cut():
    # I.4, critère 1 : une espace sécable entre deux caractères non espace
    # est une frontière entre groupes — la ponctuation fait un tick isolé.
    assert [c.position for c in cut_points("Bonjour !") if not c.secondary] == [7]
    assert ticks("Bonjour !", Family.FULL) == ["B", "onj", "our", " !"]


def test_non_breaking_space_glues():
    # l'insécable n'est jamais un point de coupure : il soude (spec I.4).
    assert [c.position for c in cut_points("Bonjour\u00a0!") if not c.secondary] == []
    assert ticks("Bonjour\u00a0!", Family.FULL) == ["B", "onj", "our\u00a0!"]
    # l'espace fine insécable (U+202F) soude de même
    assert ticks("Bonjour\u202f!", Family.FULL) == ["B", "onj", "our\u202f!"]


def test_space_before_apostrophe_word():
    points = cut_points("et j'aime")
    assert [c.position for c in points if not c.secondary] == [2]
    # la coupure du son « ai » est juste après la dernière lettre (« j ») :
    # l'apostrophe part avec le son (secondaire)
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
    # conception 2.2 : un tick est une unité de parole — jamais un espace seul, et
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
    # conception 2.2 : « oeil » se scinde en oe|il (un son /œ/), et la coupure avant
    # le son de début de mot est supprimée — l'espace est la coupure.
    assert ticks("aime oeil", Family.FULL) == ["aime", " oe", "il"]
    assert ticks("aime oeil", Family.RESTRICTED) == ["aime", " oeil"]


def test_non_breaking_space_glues_words_but_not_syllables():
    # L'insécable soude les mots qu'il entoure (un seul groupe : pas de
    # coupure de la famille restreinte), mais les sons voyelles du groupe
    # se coupent comme ailleurs — l'insécable, non lettre, part avec le
    # son qui suit (spec I.4, critère 2).
    assert ticks("a\u00a0o", Family.FULL) == ["a", "\u00a0o"]
    assert ticks("a\u00a0o", Family.RESTRICTED) == ["a\u00a0o"]
    assert ticks("mot\u00a0œil", Family.FULL) == ["m", "ot", "\u00a0œ", "il"]
    assert ticks("mot\u00a0œil", Family.RESTRICTED) == ["mot\u00a0œil"]


def test_non_breaking_space_never_creates_space_ticks():
    # conception 2.2 : jamais un tick composé d'espaces seuls, et jamais un tick qui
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


def test_restricted_family_is_the_breakable_spaces():
    # Spec I.4, critère 1 : la famille restreinte ne contient que les
    # frontières entre groupes (espaces sécables) — ni la ponctuation, ni
    # le trait d'union, ni l'insécable n'y créent de frontière.
    assert ticks("Il dit (bonjour) et part.", Family.RESTRICTED) == [
        "Il", " dit", " (bonjour)", " et", " part."
    ]
    assert ticks("peut-être c'est-à-dire", Family.RESTRICTED) == ["peut-être", " c'est-à-dire"]
    assert ticks("M.\u00a0Dupont arrive", Family.RESTRICTED) == ["M.\u00a0Dupont", " arrive"]


def test_punctuation_stays_with_its_word():
    # Les non-lettres situées entre la dernière lettre et le son partent
    # avec le son ; une ponctuation n'est jamais un tick seul tant qu'elle
    # n'est pas séparée de son mot par une espace sécable (spec I.4).
    assert ticks("Il dit (bonjour).") == ["Il", " d", "it", " (b", "onj", "our)."]
    assert ticks("\u00ab\u00a0oui\u00a0\u00bb") == ["\u00ab\u00a0ou", "i\u00a0\u00bb"]
    assert ticks("(aïe)") == ["(a", "ïe)"]
    assert ticks("Bonjour\u00a0!") == ["B", "onj", "our\u00a0!"]
    # séparée par une espace sécable, la ponctuation forme un groupe, donc
    # un tick : c'est au participant d'écrire l'espace insécable.
    assert ticks("Bonjour !") == ["B", "onj", "our", " !"]


def test_hyphen_and_apostrophe_go_with_the_following_vowel_sound():
    # Les non-lettres entre la dernière lettre et le son voyelle partent
    # avec le son : la consonne d'attaque reste avec le tick précédent.
    assert ticks("peut-être") == ["p", "eut", "-être"]
    assert ticks("allez-vous") == ["all", "ez-v", "ous"]
    assert ticks("J'aime") == ["J", "'aime"]
    assert ticks("L'eau") == ["L", "'eau"]


def test_first_vowel_sound_without_preceding_letter_is_not_cut():
    # Spec I.4, critère 2 : pas de coupure avant le premier son voyelle du
    # groupe s'il n'est précédé d'aucune lettre.
    assert ticks("aime oeil") == ["aime", " oe", "il"]
    assert ticks("(ah)") == ["(ah)"]
    assert ticks("\u00ab\u00a0oui") == ["\u00ab\u00a0ou", "i"]


def test_hyphenated_compound_is_analysed_as_one_word():
    # Le trait d'union entre deux lettres ne termine pas le mot pour le
    # repérage des sons voyelles : le e qui le précède est un e intérieur,
    # prononcé devant une consonne, élidé devant une voyelle (spec I.4).
    assert ticks("couvre-toi") == ["c", "ouvr", "e-t", "oi"]
    assert ticks("garde-fou") == ["g", "ard", "e-f", "ou"]
    assert ticks("porte-avions") == ["p", "orte", "-av", "ions"]
    assert ticks("grand-mère") == ["gr", "and-m", "ère"]
