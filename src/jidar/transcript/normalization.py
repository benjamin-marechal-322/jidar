import re
from typing import Protocol


class NumberConverter(Protocol):
    """Convertit une plage numérique en texte parlé.

    La conversion est contextuelle (1853 = année ou code ?) : l'implémentation réelle
    est un passage LLM (phase 4). L'implémentation factice sert aux tests.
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


def normalize_chunk(
    text: str,
    *,
    number_converter: NumberConverter | None = None,
    symbol_map: dict[str, str] = DEFAULT_SYMBOL_MAP,
    context: str = "",
) -> str:
    """Normalise un chunk de texte (extension incrémentale) avec son texte
    précédent (A.17).

    Même pipeline que `normalize`, mais le convertisseur de nombres reçoit le
    texte précédent + le chunk comme contexte : la normalisation d'un mot ne
    dépend que du mot et des mots précédents, jamais des mots suivants (qui
    n'existent pas encore en production incrémentale).
    """
    for old, new in APOSTROPHE_REPLACEMENTS.items():
        text = text.replace(old, new)
    for symbol in sorted(symbol_map, key=len, reverse=True):
        text = text.replace(symbol, f" {symbol_map[symbol]} ")
    if number_converter is not None:
        full = re.sub(r" +", " ", (context + " " + text) if context else text)
        text = NUMBER_PATTERN.sub(lambda m: number_converter.convert(m.group(0), full), text)
    return re.sub(r" +", " ", text).strip()


def normalize(
    text: str,
    *,
    number_converter: NumberConverter | None = None,
    symbol_map: dict[str, str] = DEFAULT_SYMBOL_MAP,
) -> str:
    """Normalise une locution avant son découpage en ticks.

    - apostrophes typographiques -> apostrophe simple,
    - symboles écrits en toutes lettres (table configurable, plus long d'abord),
    - plages numériques passées au convertisseur fourni (optionnel),
    - doubles espaces (U+0020) supprimés ; l'insécable (U+00A0) est
      préservé en interne (il soude les caractères qu'il entoure), retiré
      aux bordures comme tout espace de bordure.
    """
    return normalize_chunk(text, number_converter=number_converter, symbol_map=symbol_map)
