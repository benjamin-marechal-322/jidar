import unicodedata
from enum import Enum

from .vowel_sounds import word_vowel_sound_onsets


class Family(Enum):
    FULL = "full"
    RESTRICTED = "restricted"


# Ponctuation du critère 1 de la spec I.4 (point, virgule, point-virgule, deux-points,
# point d'exclamation/interrogation, tiret, guillemets, points de suspension, parenthèses).
# L'apostrophe simple n'en fait pas partie : « J'aime » se coupe J|'aime, pas J'|aime.
PUNCTUATION = frozenset(".,;:!?…()[]{}«»“”\"-—–")


def _is_letter(c: str) -> bool:
    return unicodedata.category(c).startswith("L")


def _runs(text: str, is_member) -> list[tuple[int, int]]:
    runs = []
    i = 0
    n = len(text)
    while i < n:
        if is_member(text[i]):
            j = i
            while j < n and is_member(text[j]):
                j += 1
            runs.append((i, j))
            i = j
        else:
            i += 1
    return runs


def _space_before_word(text: str, i: int) -> bool:
    if i + 1 >= len(text):
        return False
    c = text[i + 1]
    if c.isalpha() or c.isdigit():
        return True
    return c == "'" and i + 2 < len(text) and text[i + 2].isalpha()


def cut_points(text: str, family: Family = Family.FULL) -> list[int]:
    """Positions (0 < p < len(text)) des points de coupure de la famille demandée.

    Famille complète : (1) après une suite de ponctuation non suivie directement d'une
    autre ponctuation, (2) à n'importe quel espace précédant un mot, (3) avant le début
    de chaque son voyelle. Famille restreinte : critères 1 et 2 seulement.
    """
    positions: set[int] = set()
    for a, b in _runs(text, lambda c: c in PUNCTUATION):
        if b < len(text):
            positions.add(b)
    for i, ch in enumerate(text):
        if ch == " " and _space_before_word(text, i):
            positions.add(i)
    if family is Family.FULL:
        for start, end in _runs(text, _is_letter):
            for offset in word_vowel_sound_onsets(text[start:end]):
                p = start + offset
                # l'apostrophe s'attache au mot qui suit : « J'aime » se coupe J|'aime
                if p > 1 and text[p - 1] == "'":
                    p -= 1
                if 0 < p < len(text):
                    positions.add(p)
    return sorted(positions)


def ticks(text: str, family: Family = Family.FULL) -> list[str]:
    """Décomposition du texte en ticks (segments entre points de coupure consécutifs)."""
    boundaries = [0, *cut_points(text, family), len(text)]
    return [text[a:b] for a, b in zip(boundaries, boundaries[1:]) if a != b]
