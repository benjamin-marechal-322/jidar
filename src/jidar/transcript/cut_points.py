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

    Primaire (secondary=False) : appartient aux deux familles. Secondaire
    (son voyelle) : famille complète uniquement.
    """

    position: int
    secondary: bool = False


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


def cut_points(text: str) -> list[CutPoint]:
    """Une seule passe sur le texte : tous les points de coupure INTERNES
    (0 < position < len(texte)), triés par position — la borne finale du
    texte est ajoutée par le modèle `Event` (A.20).


    Points primaires (critères 1 et 2 de I.4, valides pour les deux familles) :
    après une suite de ponctuation non suivie directement d'une autre
    ponctuation, et à chaque espace sécable (U+0020) précédé et suivi d'un
    caractère non espace, hors tête de texte. « Espace » inclut l'insécable
    (U+00A0) : il soude les caractères qu'il entoure (I.4), il n'est jamais
    lui-même un point de coupure, et aucune coupure ne sépare deux caractères
    qu'il entoure — un tick est une unité de parole : jamais un espace seul,
    jamais un tick qui finit par un espace (A.18). L'espace de tête d'une
    partie d'extension (A.17) est la couture : sa coupure est la coupure
    finale de la base (A.20), jamais un point de la partie.

    Points secondaires (critère 3,
    famille complète uniquement) : avant le début de
    chaque son voyelle — sauf en début de mot, où le son se coupe après
    l'espace qui précède le mot (« espace » incluant l'insécable, U+00A0) :
    un tick est une unité de parole, jamais un espace seul, et aucun tick ne
    finit par un espace (A.18). La famille restreinte est exactement
    l'ensemble des points primaires. Une position marquée par les deux reste
    primaire.
    """
    primary: set[int] = set()
    for a, b in _runs(text, lambda c: c in PUNCTUATION):
        if b < len(text):
            primary.add(b)
    for i, ch in enumerate(text):
        if (
            ch == " "
            and i > 0
            and i + 1 < len(text)
            and not text[i - 1].isspace()
            and not text[i + 1].isspace()
        ):
            primary.add(i)
    secondary: set[int] = set()
    for start, end in _runs(text, _is_letter):
        for offset in word_vowel_sound_onsets(text[start:end]):
            p = start + offset
            # l'apostrophe s'attache au mot qui suit : « J'aime » se coupe J|'aime
            if p > 1 and text[p - 1] == "'":
                p -= 1
            # en début de mot, le son voyelle ne se coupe pas avant : le
            # mot commence APRÈS l'espace — un tick est une unité de parole,
            # jamais un espace seul, et aucun tick ne finit par un espace ;
            # « espace » inclut l'insécable (U+00A0) (« aime oeil » :
            # aime | oe | il, A.18)
            if 0 < p < len(text) and not text[p - 1].isspace():
                secondary.add(p)
    points = [CutPoint(p) for p in primary]
    points.extend(CutPoint(p, True) for p in secondary - primary)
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
