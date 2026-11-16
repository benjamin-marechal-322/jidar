"""Normalisation du texte brut d'une locution (spec I.4, conception 2.3)."""

import re
import unicodedata
from typing import Protocol


class NumberConverter(Protocol):
    """Écrit en toutes lettres une portée numérique, selon son contexte : le
    texte normalisé qui la précède, nombre compris — jamais ce qui la suit
    (spec I.4). Le convertisseur de production sera un appel LLM (phase 3) ;
    `FakeNumberConverter` sert aux tests.
    """

    def convert(self, number: str, context: str) -> str: ...


DEFAULT_SYMBOL_MAP: dict[str, str] = {
    "€": "euro",
    "£": "livre",
    "$": "dollar",
    "%": "pour cent",
    "+": "plus",
    "×": "fois",
    "÷": "divisé par",
    "=": "égal",
    "<": "inférieur à",
    ">": "supérieur à",
    "°": "degrés",
    "∞": "infini",
    "µ": "micro",
    "−": "moins",
    "α": "alpha",
    "β": "bêta",
    "γ": "gamma",
    "δ": "delta",
    "ε": "epsilon",
    "λ": "lambda",
    "π": "pi",
    "σ": "sigma",
    "Ω": "ohm",
    "Δ": "delta",
}

APOSTROPHE_REPLACEMENTS = {"\u2019": "'", "\u02bc": "'"}

NUMBER_PATTERN = re.compile(r"\d+(?:[.,]\d+)*")


class FakeNumberConverter:
    """Implémentation factice : chiffre à chiffre, en français."""

    _DIGITS = ("zéro", "un", "deux", "trois", "quatre", "cinq", "six", "sept", "huit", "neuf")

    def convert(self, number: str, context: str) -> str:
        return " ".join(self._DIGITS[int(c)] for c in number if c.isdigit())


def _convert_numbers(text: str, number_converter: NumberConverter, context: str) -> str:
    """Passe chaque nombre au convertisseur avec le texte normalisé qui le
    précède, nombre compris : `context`, puis le début de `text` où les
    nombres déjà rencontrés figurent convertis."""
    prefix = context + " " if context else ""
    pieces: list[str] = []
    position = 0
    for match in NUMBER_PATTERN.finditer(text):
        pieces.append(text[position : match.start()])
        before = re.sub(r" +", " ", prefix + "".join(pieces) + match.group(0)).strip()
        pieces.append(number_converter.convert(match.group(0), before))
        position = match.end()
    pieces.append(text[position:])
    return "".join(pieces)


def normalize_chunk(
    text: str,
    *,
    number_converter: NumberConverter | None = None,
    symbol_map: dict[str, str] = DEFAULT_SYMBOL_MAP,
    context: str = "",
) -> str:
    """Normalise un morceau de locution (conception 2.3) ; `context` est le
    texte normalisé qui le précède dans la locution. Aucune règle ne dépend
    du texte qui suit, qu'on ne connaît pas encore : le résultat ne dépend
    pas de l'endroit où la locution a été découpée en morceaux. Même
    pipeline que `normalize`.
    """
    text = unicodedata.normalize("NFC", text)
    for old, new in APOSTROPHE_REPLACEMENTS.items():
        text = text.replace(old, new)
    for symbol in sorted(symbol_map, key=len, reverse=True):
        text = text.replace(symbol, f" {symbol_map[symbol]} ")
    if number_converter is not None:
        text = _convert_numbers(text, number_converter, context)
    return re.sub(r" +", " ", text).strip()


def normalize(
    text: str,
    *,
    number_converter: NumberConverter | None = None,
    symbol_map: dict[str, str] = DEFAULT_SYMBOL_MAP,
) -> str:
    """Normalise une locution avant son découpage en ticks.

    - lettres accentuées recomposées (un seul caractère par lettre),
    - apostrophes typographiques -> apostrophe simple,
    - symboles écrits en toutes lettres (table configurable, plus long d'abord),
    - plages numériques passées au convertisseur fourni (optionnel),
    - doubles espaces (U+0020) supprimés ; l'insécable (U+00A0) est
      préservé en interne (il soude les caractères qu'il entoure), retiré
      aux bordures comme tout espace de bordure.
    """
    return normalize_chunk(
        text,
        number_converter=number_converter,
        symbol_map=symbol_map,
    )
