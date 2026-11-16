import pytest

from jidar.transcript.cut_points import Family, ticks
from jidar.transcript.vowel_sounds import word_vowel_sound_onsets

# Corpus de référence : mot français -> ticks attendus (famille complète).
# Chaque entrée est un cas de l'orthophonie française que la base de règles doit
# couvrir : sons voyelles, digrammes à un seul son, u silencieux, e muet,
# diphthonges, nasales. Extensible : chaque mot qui coince en jeu vient ici.
CORPUS = [
    # cas de la spec (I.4)
    ("guépard", ["gu", "ép", "ard"]),
    ("paon", ["p", "aon"]),
    ("créancier", ["cr", "é", "anc", "i", "er"]),
    ("gateau", ["g", "at", "eau"]),
    ("gâteau", ["g", "ât", "eau"]),
    ("aime", ["aime"]),
    ("les", ["l", "es"]),
    ("chatons", ["ch", "at", "ons"]),
    # e muet et e prononcé
    # la coupure est au début du SON : les consonnes restent collées au tick précédent
    ("porte", ["p", "orte"]),
    ("parler", ["p", "arl", "er"]),
    ("cher", ["ch", "er"]),
    ("femme", ["f", "emme"]),
    ("herbe", ["h", "erbe"]),
    ("maire", ["m", "aire"]),
    ("serez", ["s", "er", "ez"]),
    ("blessés", ["bl", "ess", "és"]),
    ("le", ["l", "e"]),
    ("que", ["que"]),
    ("petite", ["p", "et", "ite"]),
    # u sonore / u silencieux
    # une semi-voyelle et la voyelle qui la suit : deux sons, comme le
    # « i|er » de créancier
    ("muet", ["m", "u", "et"]),
    ("suer", ["s", "u", "er"]),
    ("tuer", ["t", "u", "er"]),
    ("cruel", ["cr", "u", "el"]),
    ("lueur", ["l", "u", "eur"]),
    ("rue", ["r", "ue"]),
    # « ue » ne note un seul son que dans « cueil »
    ("cueillir", ["c", "ue", "ill", "ir"]),
    ("accueil", ["acc", "ue", "il"]),
    ("sureau", ["s", "ur", "eau"]),
    ("aube", ["aube"]),
    ("aiguille", ["aigu", "ille"]),
    # nasales
    ("maison", ["m", "ais", "on"]),
    ("enfant", ["enf", "ant"]),
    ("matin", ["m", "at", "in"]),
    ("point", ["p", "oint"]),
    ("bonjour", ["b", "onj", "our"]),
    ("mont", ["m", "ont"]),
    ("onze", ["onze"]),
    ("temps", ["t", "emps"]),
    ("peigne", ["p", "eigne"]),
    ("peine", ["p", "eine"]),
    ("humain", ["h", "um", "ain"]),
    ("canard", ["c", "an", "ard"]),
    ("oignon", ["oign", "on"]),
    # diphthonges et sons variés
    ("histoire", ["h", "ist", "oire"]),
    ("honnête", ["h", "onn", "ête"]),
    ("hâte", ["h", "âte"]),
    ("loup", ["l", "oup"]),
    ("oui", ["ou", "i"]),
    # « oe » : un son /œ/ (digramme, comme dans oeil, oeuf) — conception 2.2
    ("oeil", ["oe", "il"]),
    ("oeuf", ["oeuf"]),
    ("choeur", ["ch", "oeur"]),
    ("oe", ["oe"]),
    ("vie", ["v", "ie"]),
    ("paie", ["p", "aie"]),
    ("rouge", ["r", "ouge"]),
    ("deux", ["d", "eux"]),
    ("bruit", ["br", "uit"]),
    ("idéal", ["id", "é", "al"]),
    ("paille", ["p", "aille"]),
    ("oxygène", ["ox", "yg", "ène"]),
    ("cœur", ["c", "œur"]),
    # une voyelle accentuée est toujours un son à part entière (spec I.4) :
    # elle ne se fond pas dans un digramme, une nasale ou « eau »
    ("réunion", ["r", "é", "un", "ion"]),
    ("réussir", ["r", "é", "uss", "ir"]),
    ("protéine", ["pr", "ot", "é", "ine"]),
    ("séisme", ["s", "é", "isme"]),
    ("préau", ["pr", "é", "au"]),
    ("poésie", ["p", "o", "és", "ie"]),
    ("poète", ["p", "o", "ète"]),
    ("maïs", ["m", "a", "ïs"]),
    ("naïf", ["n", "a", "ïf"]),
    ("héroïne", ["h", "ér", "o", "ïne"]),
    ("Noël", ["N", "o", "ël"]),
    ("Caïn", ["C", "a", "ïn"]),
    ("haïe", ["h", "a", "ïe"]),
    ("haïes", ["h", "a", "ïes"]),
    ("Isaïe", ["Is", "a", "ïe"]),
    ("ouïe", ["ou", "ïe"]),
    # ... mais devant une voyelle prononcée, le ï vaut « ille » : il ne porte
    # pas de son et reste avec ce qui précède
    ("aïeul", ["aï", "eul"]),
    ("aïeux", ["aï", "eux"]),
    ("païen", ["p", "aï", "en"]),
    ("faïence", ["f", "aï", "ence"]),
    ("glaïeul", ["gl", "aï", "eul"]),
    ("baïonnette", ["b", "aï", "onn", "ette"]),
    # exceptions : « aïe » et « thaïe » se disent comme « ail », malgré leur
    # e final
    ("aïe", ["aïe"]),
    ("Aïe", ["Aïe"]),
    ("thaïe", ["th", "aïe"]),
    # ... sauf le circonflexe, et le « ù » de « où », qui ne séparent pas
    ("où", ["où"]),
    ("goût", ["g", "oût"]),
    ("maître", ["m", "aître"]),
    ("boîte", ["b", "oîte"]),
    ("poêle", ["p", "oêle"]),
    # le e final de « -gue » est muet, comme celui de « -que » ou de « table »
    ("langue", ["l", "angue"]),
    ("langues", ["l", "angues"]),
    ("vague", ["v", "ague"]),
    ("intrigue", ["intr", "igue"]),
    ("banque", ["b", "anque"]),
    ("guerre", ["gu", "erre"]),
    ("gueule", ["gu", "eule"]),
    # un digramme suivi d'une nasale : un seul son
    ("pingouin", ["p", "ing", "ouin"]),
    # un mot qui commence par son e final
    ("es", ["es"]),
    ("parlez", ["p", "arl", "ez"]),
    ("nez", ["n", "ez"]),
]


@pytest.mark.parametrize(("word", "expected"), CORPUS)
def test_corpus_word(word, expected):
    assert ticks(word, Family.FULL) == expected


def test_onsets_are_sorted_offsets():
    onsets = word_vowel_sound_onsets("créancier")
    assert onsets == [2, 3, 6, 7]


def test_oe_onsets():
    # « oe » = un son /œ/ (digramme) : « oeil » se coupe oe|il,
    # « oeuf » et « choeur » restent en un seul son nasal.
    assert word_vowel_sound_onsets("oeil") == [0, 2]
    assert word_vowel_sound_onsets("oeuf") == [0]
    assert word_vowel_sound_onsets("choeur") == [2]
    # « oui » : « ou » puis « i », deux sons.
    assert word_vowel_sound_onsets("oui") == [0, 2]


def test_onsets_accent_insensitive():
    # pour une voyelle prononcée, l'accent ne change pas la position de la coupure
    assert word_vowel_sound_onsets("gateau") == word_vowel_sound_onsets("gâteau") == [1, 3]


def test_a_letter_whose_folding_is_several_characters_keeps_positions():
    # une syllabe coréenne se décompose en plusieurs lettres : les positions
    # restent celles du mot, sans exception
    assert word_vowel_sound_onsets("한a") == [1]
    assert ticks("한a") == ["한", "a"]


def test_empty_word_has_no_onsets():
    assert word_vowel_sound_onsets("") == []
