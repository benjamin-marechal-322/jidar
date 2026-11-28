"""Le double déterministe du service d'inférence, pour les tests (conception
7.2) : ni réseau ni modèle. Les probabilités et les générations sont données
par des fonctions du texte, fournies par le test.
"""

import re
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from .service import (
    CancelToken,
    ChatSkeleton,
    Context,
    Deadline,
    Generation,
    Sampling,
)

#: Un morceau de texte par token : un mot avec les blancs qui le précèdent, ou
#: des blancs en fin de texte.
_TOKEN = re.compile(r"\s*\S+|\s+")

#: Probabilités des candidats, d'après le texte complet (contexte et fin) et
#: les textes des candidats ; d'autres textes rendus sont des tokens hors
#: candidats, ajoutés au score (les plus probables d'un vrai service).
Scorer = Callable[[str, list[str]], dict[str, float]]

#: La réponse entière et la fin de tour, d'après le texte du contexte ; une
#: génération qui continue (son suffixe est le début de la réponse) en rend la
#: suite.
Generator = Callable[[str], tuple[str, bool]]

FAKE_SKELETON = ChatSkeleton(
    before_system="<debut><systeme>\n",
    system_to_user="\n</systeme><utilisateur>\n",
    user_to_assistant="\n</utilisateur><reponse>\n",
    end_of_turn="</reponse>",
)


@dataclass(frozen=True)
class FakeCall:
    """Trace d'un appel : son espèce (`score` ou `generate`), son échéance, les
    textes complets envoyés (un par fin, ou un seul) et, pour une génération,
    le nombre de tokens demandés."""

    kind: str
    deadline: Deadline
    texts: tuple[str, ...]
    max_tokens: int | None = None


def uniform_scorer(text: str, candidates: list[str]) -> dict[str, float]:
    return {candidate: 1 / len(candidates) for candidate in candidates}


def silent_generator(text: str) -> tuple[str, bool]:
    return "", True


class FakeInferenceService:
    """Service d'inférence déterministe : un token par mot (avec ses blancs),
    probabilités et générations données par `scorer` et `generator`.

    `gate` permet de bloquer les appels pour tester l'annulation : tant
    qu'elle est fermée, un appel attend, et revient en `Cancelled` si son
    jeton est annulé ; `waiting` signale qu'un appel attend.

    Pas de cache de tokenisation, à dessein : `tokenized` trace chaque
    appel, pour que les tests vérifient le cache du participant.
    """

    def __init__(
        self,
        scorer: Scorer = uniform_scorer,
        generator: Generator = silent_generator,
        skeleton: ChatSkeleton = FAKE_SKELETON,
    ) -> None:
        self.scorer = scorer
        self.generator = generator
        self.skeleton = skeleton
        self.calls: list[FakeCall] = []
        #: les demandes de gabarit : options et token de fin de tour déclaré
        self.skeleton_requests: list[tuple[dict[str, Any], str | None, str | None]] = []
        self.released: list[Context] = []
        self.gate = threading.Event()
        self.gate.set()
        self.waiting = threading.Event()
        self._lock = threading.Lock()
        self._ids: dict[str, int] = {}
        self._texts: list[str] = []
        self.tokenized: list[str] = []

    # --- tokens ---------------------------------------------------------

    def _id(self, piece: str) -> int:
        with self._lock:
            if piece not in self._ids:
                self._ids[piece] = len(self._texts)
                self._texts.append(piece)
            return self._ids[piece]

    def tokenize(self, text: str) -> list[int]:
        self.tokenized.append(text)
        return [self._id(piece) for piece in _TOKEN.findall(text)]

    def detokenize(self, tokens: Sequence[int]) -> str:
        """Le texte des tokens (propre au double)."""
        return "".join(self._texts[t] for t in tokens)

    def token_text(self, token: int) -> str:
        return self._texts[token]

    def split(self, produced: str) -> list[str]:
        """Les tokens d'une génération : un mot par token ; un double dérivé
        peut couper autrement."""
        return _TOKEN.findall(produced)

    # --- contextes ------------------------------------------------------

    def context(self, tokens: Sequence[int]) -> Context:
        return Context(tuple(tokens))

    def release(self, context: Context) -> None:
        self.released.append(context)

    def chat_skeleton(
        self,
        options: dict[str, Any],
        end_token: str | None = None,
        reply_suffix: str | None = None,
    ) -> ChatSkeleton:
        self.skeleton_requests.append((options, end_token, reply_suffix))
        return self.skeleton

    # --- opérations -----------------------------------------------------

    def _pass_gate(self, token: CancelToken) -> None:
        token.check()
        if self.gate.is_set():
            return
        self.waiting.set()
        wake = threading.Event()
        try:
            with token.watch(wake.set):
                while not self.gate.is_set() and not wake.is_set():
                    wake.wait(0.005)
        finally:
            self.waiting.clear()

    def score(
        self,
        context: Context,
        branches: Sequence[Sequence[int]],
        candidates: Sequence[int],
        deadline: Deadline,
        token: CancelToken,
    ) -> list[dict[int, float]]:
        texts = tuple(self.detokenize(context.tokens + tuple(b)) for b in branches)
        self.calls.append(FakeCall("score", deadline, texts))
        self._pass_gate(token)
        names = [self.token_text(c) for c in candidates]
        results = []
        for text in texts:
            probabilities = self.scorer(text, names)
            score = {c: probabilities.get(n, 0.0) for c, n in zip(candidates, names)}
            for name, p in probabilities.items():
                if name not in names:
                    score[self._id(name)] = p
            results.append(score)
        return results

    def generate(
        self,
        context: Context,
        suffix: Sequence[int],
        max_tokens: int,
        sampling: Sampling,
        constraint: str | None,
        deadline: Deadline,
        token: CancelToken,
    ) -> Generation:
        text = self.detokenize(context.tokens + tuple(suffix))
        self.calls.append(FakeCall("generate", deadline, (text,), max_tokens))
        self._pass_gate(token)
        produced, end_of_turn = self.generator(self.detokenize(context.tokens))
        # le générateur donne la réponse entière au prompt : une continuation
        # (le suffixe en est le début) en rend la suite
        written = self.detokenize(suffix)
        if suffix and produced.startswith(written):
            produced = produced[len(written):]
        if constraint is not None and not re.fullmatch(constraint, produced):
            raise ValueError(f"génération hors contrainte : {produced!r}")
        pieces = self.split(produced)
        if len(pieces) > max_tokens:
            pieces, end_of_turn = pieces[:max_tokens], False
        tokens = tuple(self._id(p) for p in pieces)
        return Generation("".join(pieces), tokens, end_of_turn)
