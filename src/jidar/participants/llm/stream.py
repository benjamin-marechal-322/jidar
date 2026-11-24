"""La génération continue d'une locution ou d'une pensée (conception 7.4).

Le modèle répond comme s'il générait d'un seul tenant jusqu'au bout : chaque
génération reprend le prompt de départ, suivi de **tous les tokens bruts**
générés depuis, tels quels. Ce qu'on en reprend — ajouté à la locution ou à
la pensée — s'arrête à la dernière fin de mot ; les tokens qui suivent restent
en réserve et la génération suivante les prolonge : un mot long n'est jamais
régénéré, donc pas défavorisé.

Un flux ne vaut que tant que le contexte du participant n'a pas changé : une
annotation, une troncature le rendent caduc, et la génération repart d'un
nouveau prompt, construit sur la version reprise (normalisée) du texte.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from jidar.inference import CancelToken, InferenceService, Sampling

logger = logging.getLogger(__name__)

#: Ce qui sépare les mots ; les espaces insécables n'en sont pas (spec I.4).
SEPARATORS = " \n"
#: Le caractère de remplacement que rend la détokenisation d'un caractère
#: inachevé (des octets d'un caractère coupé en plusieurs tokens).
_INCOMPLETE = "�"
#: Un caractère UTF-8 tient en 4 octets au plus.
_MAX_BYTES = 4


@dataclass
class Stream:
    """Un flux de génération : le prompt de départ, les tokens bruts générés
    depuis, et combien en sont déjà repris. `final` quand le modèle a fini
    (fin de tour, génération écourtée) : la suite ne sera plus demandée.
    `horizon` : pour une pensée, la frontière d'une annotation que le prompt
    de départ ne contient pas encore — le flux ne vaut que jusque-là."""

    prompt: tuple[int, ...]
    raw: list[int] = field(default_factory=list)
    taken: int = 0
    final: bool = False
    horizon: int | None = None

    @property
    def pending(self) -> int:
        """Les tokens en réserve : générés, pas encore repris."""
        return len(self.raw) - self.taken

    def copy(self) -> "Stream":
        return replace(self, raw=list(self.raw))


class TokenTexts:
    """Les textes des tokens, pour couper aux fins de mot et grouper les
    octets d'un caractère : un token seul se détokenise une fois (cache)."""

    def __init__(self, service: InferenceService):
        self._service = service
        self._texts: dict[int, str] = {}

    def text(self, token: int) -> str:
        if token not in self._texts:
            self._texts[token] = self._service.detokenize([token])
        return self._texts[token]

    def incomplete(self, tokens: Sequence[int]) -> bool:
        """Les tokens finissent-ils au milieu d'un caractère ?"""
        if not tokens or not self.text(tokens[-1]).endswith(_INCOMPLETE):
            return False
        return self._service.detokenize(tokens[-_MAX_BYTES:]).endswith(_INCOMPLETE)

    def word_boundary(self, tokens: Sequence[int], j: int) -> bool:
        """Entre les tokens j-1 et j, une frontière entre mots : un blanc finit
        l'un ou commence l'autre."""
        return (self.text(tokens[j - 1]).endswith(tuple(SEPARATORS))
                or self.text(tokens[j]).startswith(tuple(SEPARATORS)))

    def ticks(self, tokens: Sequence[int]) -> list[tuple[int, ...]]:
        """Les tokens groupés par tick : un token par tick, sauf les tokens qui
        forment ensemble un même caractère, qui ne font qu'un tick (spec
        III.4)."""
        groups: list[tuple[int, ...]] = []
        current: list[int] = []
        for token in tokens:
            current.append(token)
            if not self.incomplete(current):
                groups.append(tuple(current))
                current = []
        if current:  # un caractère inachevé au bout : il compte pour un tick
            groups.append(tuple(current))
        return groups


def extend(
    service: InferenceService,
    texts: TokenTexts,
    stream: Stream,
    size: int,
    sampling: Sampling,
    charset: str,
    deadline,
    token: CancelToken,
) -> None:
    """Prolonge le flux de `size` tokens. Au début du flux, la génération
    commence par une espace (contrainte `( {charset})?`) : elle ne peut pas
    prolonger le dernier mot du prompt ; une continuation ne prend que le jeu
    de caractères — la grammaire repart de zéro à chaque génération : la
    continuation équivaut à une génération d'un seul tenant parce que le jeu
    est une étoile sur une classe de caractères. Une génération plus courte
    que demandée finit le flux. Des octets d'un caractère inachevé au bout sont
    retirés : une génération nouvelle repart d'un caractère entier (sa
    contrainte le veut), et les régénère ; `size` ≥ 4 (fiche) garantit qu'il
    en reste."""
    constraint = charset if stream.raw else f"( {charset})?"
    generation = service.generate(
        service.context(stream.prompt), stream.raw, size, sampling, constraint, deadline, token
    )
    stream.raw += generation.tokens
    stream.final = generation.end_of_turn or len(generation.tokens) < size
    if stream.final and not generation.end_of_turn:
        logger.warning("génération écourtée sans fin de tour (%d tokens sur %d) : fin du flux",
                       len(generation.tokens), size)
    if not stream.final:
        for _ in range(_MAX_BYTES - 1):
            if len(stream.raw) <= stream.taken or not texts.incomplete(stream.raw):
                break
            stream.raw.pop()


def take(texts: TokenTexts, stream: Stream) -> tuple[list[int], bool]:
    """Les tokens à reprendre du flux, et si le flux s'achève avec eux. Un saut
    de ligne finit la locution ou la pensée : on reprend jusqu'au token qui le
    porte, compris, et le flux s'achève. Un flux fini se reprend en entier.
    Sinon, on reprend jusqu'à la dernière frontière entre mots : le mot qui
    suit est peut-être inachevé, il reste en réserve."""
    raw, start = stream.raw, stream.taken
    end = None
    for j in range(start, len(raw)):
        if "\n" in texts.text(raw[j]):
            end, finished = j + 1, True
            break
    if end is None:
        if stream.final:
            end, finished = len(raw), True
        else:
            ends_blank = len(raw) > start and texts.text(raw[-1]).endswith(tuple(SEPARATORS))
            end = len(raw) if ends_blank else next(
                (j for j in range(len(raw) - 1, start, -1) if texts.word_boundary(raw, j)),
                start,
            )
            finished = False
    stream.taken = end
    if finished:
        stream.final = True
    return raw[start:end], finished
