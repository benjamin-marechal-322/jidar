import pytest

from jidar.transcript.cut_points import Family, ticks
from jidar.transcript.vowel_sounds import word_vowel_sound_onsets

# Corpus de référence : mot français -> ticks attendus (famille complète).
# Chaque entrée est un cas de l'orthophonie française que la base de règles doit
# couvrir : sons voyelles, digrammes à un seul son, u silencieux, e muet,
# diphthonges, nasales. Extensible : chaque mot qui coince en jeu vient ici.
CORPUS = [
    # cas de la spec et de ses amendements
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
    ("muet", ["m", "uet"]),
    ("suer", ["s", "uer"]),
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
    # « oe » : un son /œ/, forme pliée de œ (cœur, oeil) — A.18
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
]


@pytest.mark.parametrize(("word", "expected"), CORPUS)
def test_corpus_word(word, expected):
    assert ticks(word, Family.FULL) == expected


def test_onsets_are_sorted_offsets():
    onsets = word_vowel_sound_onsets("créancier")
    assert onsets == [2, 3, 6, 7]


def test_oe_onsets():
    # « oe » = un son /œ/ (forme pliée de œ) : « oeil » se coupe oe|il,
    # « oeuf » et « choeur » restent en un seul son nasal.
    assert word_vowel_sound_onsets("oeil") == [0, 2]
    assert word_vowel_sound_onsets("oeuf") == [0]
    assert word_vowel_sound_onsets("choeur") == [2]
    # « oui » est inchangé : « ou » puis « i », deux sons.
    assert word_vowel_sound_onsets("oui") == [0, 2]


def test_onsets_accent_insensitive():
    # pour une voyelle prononcée, l'accent ne change pas la position de la coupure
    assert word_vowel_sound_onsets("gateau") == word_vowel_sound_onsets("gâteau") == [1, 3]


def test_empty_word_has_no_onsets():
    assert word_vowel_sound_onsets("") == []
