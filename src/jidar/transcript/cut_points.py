"""Points de coupure d'une locution (spec I.4, « Découpage en ticks »)."""

import unicodedata
from dataclasses import dataclass
from enum import Enum

from .vowel_sounds import word_vowel_sound_onsets


class Family(Enum):
    FULL = "full"
    RESTRICTED = "restricted"


@dataclass(frozen=True)
class CutPoint:
    """Point de coupure dans le texte.

    Primaire (`secondary=False`) : frontière entre deux groupes, à une
    espace sécable — appartient aux deux familles. Secondaire (avant un son
    voyelle, à l'intérieur d'un groupe) : famille complète uniquement.
    """

    position: int
    secondary: bool = False


def _is_letter(c: str) -> bool:
    return unicodedata.category(c).startswith("L")


def _runs(text: str, is_member, start: int = 0, end: int | None = None) -> list[tuple[int, int]]:
    """Suites maximales `[a, b[` de caractères vérifiant `is_member` dans
    `text[start:end]`."""
    end = len(text) if end is None else end
    runs = []
    i = start
    while i < end:
        if is_member(text[i]):
            j = i
            while j < end and is_member(text[j]):
                j += 1
            runs.append((i, j))
            i = j
        else:
            i += 1
    return runs


def _words(text: str, start: int, end: int) -> list[list[int]]:
    """Les mots d'un groupe `text[start:end]`, pour le repérage des sons
    voyelles : chaque mot est la liste des positions de ses lettres. Un mot
    est une suite de lettres ; un trait d'union entre deux lettres ne
    termine pas le mot — un mot composé est analysé d'un bloc (le e qui
    précède le trait d'union est un e intérieur : « couvre-toi » →
    `c|ouvr|e-t|oi`, spec I.4)."""
    words: list[list[int]] = []
    k = start
    while k < end:
        if not _is_letter(text[k]):
            k += 1
            continue
        letters: list[int] = []
        while k < end:
            if _is_letter(text[k]):
                letters.append(k)
            elif not (text[k] == "-" and k + 1 < end and _is_letter(text[k + 1])):
                break
            k += 1
        words.append(letters)
    return words


def cut_points(text: str) -> list[CutPoint]:
    """Les points de coupure INTERNES du texte (0 < position < len(texte)),
    triés par position. La borne finale du texte n'en fait pas partie : le
    transcript du moteur, qui construit le contenu canonique, l'ajoute
    (conception 2.3).

    Le texte est une suite de groupes — suites maximales de caractères
    autres que l'espace sécable (U+0020) — séparés par des espaces
    sécables (spec I.4) :

    1. points primaires, entre deux groupes : à chaque espace sécable
       précédée et suivie d'un caractère non espace (« espace » incluant
       l'insécable U+00A0) — l'espace est porté par le tick suivant ;
    2. points secondaires, à l'intérieur d'un groupe : avant chaque son
       voyelle, juste après la dernière lettre qui précède ce son ; aucune
       coupure avant le premier son du groupe s'il n'est précédé d'aucune
       lettre. Les sons voyelles sont repérés sur chaque mot du groupe
       (`word_vowel_sound_onsets`, un mot composé avec trait d'union
       d'un bloc) ; les caractères non lettres
       (apostrophe, trait d'union, ponctuation, insécable) situés entre la
       dernière lettre et le son partent avec le son.

    La famille restreinte est exactement l'ensemble des points primaires.
    Un tick n'est jamais un espace seul et ne finit jamais par un espace.
    """
    n = len(text)
    primary = {
        i
        for i, ch in enumerate(text)
        if ch == " " and 0 < i < n - 1 and not text[i - 1].isspace() and not text[i + 1].isspace()
    }
    secondary: set[int] = set()
    for group_start, group_end in _runs(text, lambda c: c != " "):
        for letters in _words(text, group_start, group_end):
            word = "".join(text[k] for k in letters)
            for offset in word_vowel_sound_onsets(word):
                k = letters[offset] - 1
                while k >= group_start and not _is_letter(text[k]):
                    k -= 1
                if k >= group_start:
                    secondary.add(k + 1)
    # un point secondaire suit une lettre : il n'est jamais sur une espace
    points = [CutPoint(p) for p in primary]
    points.extend(CutPoint(p, True) for p in secondary)
    points.sort(key=lambda c: c.position)
    return points


def ticks(text: str, family: Family = Family.FULL) -> list[str]:
    """Décomposition du texte en ticks (segments entre points de coupure
    consécutifs de la famille demandée)."""
    points = cut_points(text)
    if family is Family.RESTRICTED:
        points = [c for c in points if not c.secondary]
    boundaries = [0, *(c.position for c in points), len(text)]
    return [text[a:b] for a, b in zip(boundaries, boundaries[1:]) if a != b]
