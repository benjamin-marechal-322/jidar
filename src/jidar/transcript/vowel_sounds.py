import unicodedata

VOWEL_LETTERS = frozenset("aeiouy")
OEMIN = "œ"

# Unités sonores multi-lettres, reconnues d'abord au plus long (digrammes avant lettres seules).
# « oe » = un son /œ/ dans les mots écrits avec ce digramme (oeil, oeuf, choeur) ;
# la ligature œ se plie en « o » et passe par le digramme « ou » (cœur -> cour) ;
# l'ancienne entrée « œu » était morte — le pliage ne produit jamais « œu ».
DIPHTHONGS = frozenset({"au", "ou", "oi", "oy", "ai", "ei", "eu", "ue", "ui", "oe"})
NASAL_UNITS = frozenset(
    {"on", "om", "an", "am", "en", "em", "in", "im", "un", "um", "ain", "ien", "ym"}
)
# gu + e/i : le u ne porte pas de son (guépard, aiguille) ; le son démarre au e/i.
GU_UNITS = frozenset({"gue", "gui"})
# fins de mot où le e final est prononcé (parler, chapel, serez...)
PRONOUNCED_FINAL_E_ENDINGS = frozenset({"er", "ir", "ur", "or", "el", "ol", "al", "ul", "il", "ez"})
# mots courts où le e final est prononcé (le, les, mes...)
SCHWA_WORDS = frozenset(
    {
        "le", "les", "de", "des", "me", "mes", "te", "tes",
        "se", "ses", "ne", "nes", "je", "jes", "ce", "ces",
    }
)


def _is_vowel_char(c: str) -> bool:
    return c in VOWEL_LETTERS or c == OEMIN


def _fold(char: str) -> str:
    base = unicodedata.normalize("NFD", char)
    return "".join(c for c in base if not unicodedata.combining(c)).lower()


def _folded(word: str) -> str:
    return "".join(_fold(c) for c in word)


def _is_plain(char: str) -> bool:
    return not any(unicodedata.combining(c) for c in unicodedata.normalize("NFD", char))


def _nasal_holds(f: str, i: int, length: int, n: int) -> bool:
    j = i + length
    if j >= n:
        return True
    c = f[j]
    if _is_vowel_char(c):
        return f[j:] == "e"
    return True


def _is_silent_u(f: str, i: int, n: int) -> bool:
    if i == 0 or i + 1 >= n:
        return False
    return _is_vowel_char(f[i - 1]) and not _is_vowel_char(f[i + 1])


def _is_silent_e(f: str, i: int, n: int) -> bool:
    k = i + 1
    while k < n and f[k] in "sz":
        k += 1
    if k != n:
        return (i + 1) < n and _is_vowel_char(f[i + 1])
    if i == 0:
        return False
    if f[i : i + 2] in PRONOUNCED_FINAL_E_ENDINGS:
        return False
    return f[:n] not in SCHWA_WORDS


def _match_unit(f: str, plain: list[bool], i: int, n: int) -> tuple[int, int | None]:
    """Renvoie (longueur, offset du son voyelle dans l'unité ou None)."""
    if f[i : i + 3] == "eau":
        return 3, 0
    if f[i : i + 3] in GU_UNITS:
        return 3, 2
    if f[i : i + 3] in NASAL_UNITS and _nasal_holds(f, i, 3, n):
        return 3, 0
    if f[i : i + 2] == "qu":
        return 2, None
    c = f[i]
    if _is_vowel_char(c):
        # Une voyelle accentuée est toujours un son à part entière : elle ne fusionne
        # jamais avec une nasale suivante (créancier : /e/ puis /ɑ̃/, deux sons).
        if plain[i]:
            for length in (3, 2):
                nasal = f[i + 1 : i + 1 + length]
                if nasal in NASAL_UNITS and _nasal_holds(f, i + 1, length, n):
                    return 1 + length, 0
        if f[i : i + 2] in DIPHTHONGS:
            for length in (3, 2):
                nasal = f[i + 2 : i + 2 + length]
                if nasal in NASAL_UNITS and _nasal_holds(f, i + 2, length, n):
                    return 2 + length, 0
            return 2, 0
        if c == "u" and _is_silent_u(f, i, n):
            return 1, None
        if c == "e" and plain[i] and _is_silent_e(f, i, n):
            return 1, None
        return 1, 0
    return 1, None


def word_vowel_sound_onsets(word: str) -> list[int]:
    """Offsets dans le mot où commence un son voyelle (noyau syllabique).

    La coupure se fait au début du SON, pas de la lettre : le u de « guépard » reste
    avec le g, « paon » n'est pas scindé entre a et on (un seul son nasal), et
    « créancier » est scindé entre deux sons voyelles adjacents. « oe » est
    un son /œ/ unique (digramme, comme dans oeil, oeuf) : « oeil » se coupe
    oe|il (A.18).
    """
    f = _folded(word)
    n = len(f)
    plain = [_is_plain(c) for c in word]
    onsets: list[int] = []
    i = 0
    while i < n:
        length, onset = _match_unit(f, plain, i, n)
        if onset is not None:
            onsets.append(i + onset)
        i += length
    return onsets
