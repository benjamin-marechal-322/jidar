"""Repérage des sons voyelles d'un mot, pour le découpage en ticks (spec I.4,
conception 2.2)."""

import unicodedata

VOWEL_LETTERS = frozenset("aeiouy")
OEMIN = "œ"

# Unités sonores multi-lettres, reconnues d'abord au plus long (digrammes avant lettres seules).
# « oe » = un son /œ/ dans les mots écrits avec ce digramme (oeil, oeuf, choeur) ;
# la ligature œ est une voyelle à elle seule, suivie d'un u silencieux dans « œu »
# (cœur, œuf : un seul son).
# « ue » n'en est un que dans « cueil » : voir `_is_diphthong`.
DIPHTHONGS = frozenset({"au", "ou", "oi", "oy", "ai", "ei", "eu", "ui", "oe"})
NASAL_UNITS = frozenset(
    {"on", "om", "an", "am", "en", "em", "in", "im", "un", "um", "ain", "ien", "ym"}
)
# gu + e/i : le u ne porte pas de son (guépard, aiguille) ; le son démarre au e/i.
GU_UNITS = frozenset({"gue", "gui"})
# mots courts où le e final est prononcé (le, les, mes...)
SCHWA_WORDS = frozenset(
    {
        "le", "les", "de", "des", "me", "mes", "te", "tes",
        "se", "ses", "ne", "je", "ce", "ces",
    }
)

# Mots qui échappent aux règles : le mot, en minuscules, et le début de
# chacun de ses sons voyelles. « aïe » et « thaïe » se disent comme « ail » :
# leur ï vaut « ille » bien qu'un e final muet le suive (voir `_is_glide`).
EXCEPTIONS: dict[str, tuple[int, ...]] = {"aïe": (0,), "thaïe": (2,), "thaïes": (2,)}


def _is_vowel_char(c: str) -> bool:
    return c in VOWEL_LETTERS or c == OEMIN


# Accents qui n'empêchent pas une lettre de se fondre dans l'unité sonore
# commencée avant elle : le circonflexe (goût, maître, poêle) et l'accent
# grave du u (où). Les autres marquent un son à part entière (spec I.4) :
# ré|union, ma|ïs, po|ète.
CIRCUMFLEX = "\u0302"
GRAVE = "\u0300"
DIAERESIS = "\u0308"


def _marks(char: str) -> frozenset[str]:
    """Les signes diacritiques d'une lettre."""
    return frozenset(c for c in unicodedata.normalize("NFD", char) if unicodedata.combining(c))


def _fold(char: str) -> str:
    """La lettre sans ses accents, en minuscule : toujours un seul caractère,
    pour que les positions dans le mot replié soient celles du mot. Une
    lettre dont le repli en ferait plusieurs (une syllabe coréenne) est
    gardée telle quelle."""
    base = unicodedata.normalize("NFD", char)
    folded = "".join(c for c in base if not unicodedata.combining(c)).lower()
    return folded if len(folded) == 1 else char


def _folded(word: str) -> str:
    return "".join(_fold(c) for c in word)


def _is_glide(f: str, marks: list[frozenset[str]], i: int) -> bool:
    """Le ï en `i` vaut-il « ille » ? Oui devant une voyelle prononcée : il ne
    porte alors pas de son et reste avec ce qui précède (aï|eul, p|aï|en).
    Devant une consonne, en fin de mot ou devant un e final muet, c'est un
    son à part entière (m|a|ïs, h|a|ïe)."""
    if f[i] != "i" or marks[i] != {DIAERESIS}:
        return False
    return _is_vowel_char(f[i + 1 : i + 2]) and f[i + 1 :] not in ("e", "es")


def _nasal_holds(f: str, i: int, length: int, n: int) -> bool:
    j = i + length
    if j >= n:
        return True
    c = f[j]
    if _is_vowel_char(c):
        return f[j:] == "e"
    return True


def _nasal_at(f: str, mergeable: list[bool], start: int, n: int) -> int:
    """Longueur de la nasale qui commence en `start` et dont les lettres
    peuvent se fondre dans l'unité en cours ; 0 s'il n'y en a pas."""
    for length in (3, 2):
        letters = slice(start, start + length)
        if (
            f[letters] in NASAL_UNITS
            and all(mergeable[letters])
            and _nasal_holds(f, start, length, n)
        ):
            return length
    return 0


def _is_silent_u(f: str, plain: list[bool], i: int, n: int) -> bool:
    """Un u sans son : devant une consonne, après « œ » (cœur) ou après un e
    sans accent déjà pris dans une unité (oeuf, gueule)."""
    if i == 0 or i + 1 >= n:
        return False
    after_e = f[i - 1] == OEMIN or (f[i - 1] == "e" and plain[i - 1])
    return after_e and not _is_vowel_char(f[i + 1])


def _is_diphthong(f: str, i: int) -> bool:
    """Les deux lettres en `i` notent-elles un seul son ? « ue » ne le fait
    que dans « cueil » (cueillir, accueil) : ailleurs le u et le e sont deux
    sons (muet, cruel), comme le « i|er » de créancier."""
    pair = f[i : i + 2]
    if pair == "ue":
        return f[i - 1 : i] == "c" and f[i + 2 : i + 4] == "il"
    return pair in DIPHTHONGS


def _is_silent_e(f: str, i: int, n: int) -> bool:
    """Le e sans accent en `i` est-il muet ?

    - Au milieu du mot (autre chose que des s ou des z le suit) : muet
      seulement devant une voyelle (geai) ; sonore sinon (petit, parler).
    - En fin de mot, suivi au plus de s ou de z : sonore s'il commence le
      mot (es), devant un z (parlez, nez) et dans les mots courts (le,
      les) ; muet sinon (table, tables)."""
    k = i + 1
    while k < n and f[k] in "sz":
        k += 1
    if k != n:
        return (i + 1) < n and _is_vowel_char(f[i + 1])
    if i == 0:
        return False
    if f[i : i + 2] == "ez":  # parlez, nez : le e est sonore
        return False
    return f[:n] not in SCHWA_WORDS


def _match_unit(
    f: str, plain: list[bool], mergeable: list[bool], i: int, n: int
) -> tuple[int, int | None]:
    """Renvoie (longueur, offset du son voyelle dans l'unité ou None).

    Une voyelle accentuée est toujours un son à part entière (spec I.4) :
    elle ne commence ni digramme, ni « eau », ni voyelle nasalisée
    (créancier : é puis an), et une unité de plusieurs lettres n'est
    reconnue que si celles qui suivent la première peuvent s'y fondre
    (`mergeable` : ma|ïs, mais maître)."""
    rest_merges = all(mergeable[i + 1 : i + 3])
    if f[i : i + 3] == "eau" and plain[i] and rest_merges:
        return 3, 0
    if f[i : i + 3] in GU_UNITS:
        if f[i:] in ("gue", "gues") and plain[i + 2]:
            return 3, None  # langue, vagues : e final muet, comme dans « -que »
        return 3, 2
    if f[i : i + 3] in NASAL_UNITS and rest_merges and _nasal_holds(f, i, 3, n):
        return 3, 0
    if f[i : i + 2] == "qu":
        return 2, None
    c = f[i]
    if not _is_vowel_char(c):
        return 1, None
    if plain[i]:
        nasal = _nasal_at(f, mergeable, i + 1, n)
        if nasal:
            return 1 + nasal, 0  # paon, faim
        if _is_diphthong(f, i) and mergeable[i + 1]:
            return 2 + _nasal_at(f, mergeable, i + 2, n), 0  # loup, pingouin
    if c == "u" and _is_silent_u(f, plain, i, n):
        return 1, None
    if c == "e" and plain[i] and _is_silent_e(f, i, n):
        return 1, None
    return 1, 0


def word_vowel_sound_onsets(word: str) -> list[int]:
    """Positions, dans le mot, du début de chaque son voyelle (noyau de
    syllabe).

    Le son peut s'écrire avec plusieurs lettres et certaines lettres n'en
    portent pas : le u de « guépard » ne porte pas de son, « paon » n'a qu'un
    son nasal, « créancier » a deux sons voyelles adjacents, « oe » est un
    seul son (« oeil » → `oe|il`). Quelques mots échappent aux règles
    (`EXCEPTIONS`).
    """
    exception = EXCEPTIONS.get(word.lower())
    if exception is not None:
        return list(exception)
    f = _folded(word)
    n = len(f)
    marks = [_marks(c) for c in word]
    plain = [not m for m in marks]
    mergeable = [m <= {CIRCUMFLEX} or (c == "u" and m == {GRAVE}) for c, m in zip(f, marks)]
    onsets: list[int] = []
    i = 0
    while i < n:
        if _is_glide(f, marks, i):
            i += 1
            continue
        length, onset = _match_unit(f, plain, mergeable, i, n)
        if onset is not None:
            onsets.append(i + onset)
        i += length
    return onsets
