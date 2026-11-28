"""L'interface du service d'inférence (conception 7.2) : contextes, jeton
d'annulation, échéances, et les opérations `tokenize`, `chat_skeleton`,
`score` et `generate`.

Le service ne sait rien du jeu : il manipule des tokens et du texte. Un
adaptateur par serveur la réalise (`SGLangService`) ; `FakeInferenceService`
en est le double déterministe des tests. Une seule instance est partagée par
tous les participants LLM et appelée depuis plusieurs fils.
"""

import threading
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Protocol


class Cancelled(Exception):
    """L'appel a été interrompu par son jeton d'annulation."""


class CancelToken:
    """Le jeton d'annulation d'une demande du moteur (conception 7.2) : il
    accompagne tous les appels au service que la demande déclenche.

    `cancel()` est appelable depuis n'importe quel fil : les requêtes en
    cours attachées au jeton sont interrompues (leurs appels lèvent
    `Cancelled`), et tout appel fait ensuite avec ce jeton lève `Cancelled`
    d'emblée.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cancelled = False
        self._callbacks: dict[int, Callable[[], None]] = {}
        self._next = 0

    @property
    def cancelled(self) -> bool:
        return self._cancelled

    def cancel(self) -> None:
        """Annule : appelle une fois chaque rappel enregistré (`watch`)."""
        with self._lock:
            if self._cancelled:
                return
            self._cancelled = True
            callbacks = list(self._callbacks.values())
            self._callbacks.clear()
        for callback in callbacks:
            callback()

    def check(self) -> None:
        """Lève `Cancelled` si le jeton est annulé."""
        if self._cancelled:
            raise Cancelled()

    @contextmanager
    def watch(self, on_cancel: Callable[[], None]) -> Iterator[None]:
        """Enregistre `on_cancel` le temps du bloc — l'adaptateur y interrompt
        sa requête en cours. Lève `Cancelled` à l'entrée si le jeton est déjà
        annulé, et à la sortie s'il l'a été pendant le bloc.
        """
        with self._lock:
            if self._cancelled:
                raise Cancelled()
            key = self._next
            self._next += 1
            self._callbacks[key] = on_cancel
        try:
            yield
        finally:
            with self._lock:
                self._callbacks.pop(key, None)
        self.check()


#: L'échéance d'une requête (conception 7.2) : le premier marqueur concerné
#: par la réponse, `(index d'événement, frontière)` ; les échéances se
#: comparent dans l'ordre lexicographique, la plus petite est la plus urgente.
#: `None` : travail de fond, après tout le reste.
Deadline = tuple[int, int] | None

#: Priorité d'une requête sans échéance : après toutes les autres.
BACKGROUND_PRIORITY = 2**62

_BOUNDARIES_PER_EVENT = 2**24


def deadline_priority(deadline: Deadline) -> int:
    """L'entier qui conserve l'ordre des échéances (plus petit = plus urgent),
    pour un serveur qui ordonne ses requêtes par un entier."""
    if deadline is None:
        return BACKGROUND_PRIORITY
    event_index, boundary = deadline
    if not 0 <= boundary < _BOUNDARIES_PER_EVENT or event_index < 0:
        raise ValueError(f"échéance hors des bornes : {deadline}")
    return min(event_index * _BOUNDARIES_PER_EVENT + boundary, BACKGROUND_PRIORITY - 1)


@dataclass(frozen=True)
class Context:
    """Un préfixe de tokens, qui ne fait que s'allonger (conception 7.2) :
    plusieurs opérations sur un même contexte partagent son calcul.

    Pour un adaptateur sans état, ce n'est que la liste des tokens ; `handle`
    est réservé à un adaptateur à sessions.
    """

    tokens: tuple[int, ...]
    handle: Any = field(default=None, compare=False)

    def extend(self, tokens: Sequence[int]) -> "Context":
        """Le contexte prolongé de `tokens`."""
        return Context(self.tokens + tuple(tokens), self.handle)

    def __len__(self) -> int:
        return len(self.tokens)


@dataclass(frozen=True)
class Sampling:
    """Comment tirer les tokens générés."""

    temperature: float = 1.0
    top_k: int | None = None
    top_p: float | None = None


@dataclass(frozen=True)
class Generation:
    """Le résultat d'une génération : le texte produit, ses tokens, et si le
    modèle a émis sa fin de tour (non comprise dans le texte)."""

    text: str
    tokens: tuple[int, ...]
    end_of_turn: bool


@dataclass(frozen=True)
class ChatSkeleton:
    """Les textes du gabarit de chat du modèle autour des messages (conception
    7.3), découverts en rendant une conversation factice : avant le message
    système, entre système et utilisateur, entre utilisateur et la réponse
    (l'ouverture de la réponse), et après une réponse (la fin de tour).
    """

    before_system: str
    system_to_user: str
    user_to_assistant: str
    end_of_turn: str


class InferenceService(Protocol):
    """Le service d'inférence (conception 7.2). Opérations synchrones,
    appelables depuis plusieurs fils ; chacune lève `Cancelled` si son jeton
    est annulé avant ou pendant l'appel.
    """

    def context(self, tokens: Sequence[int]) -> Context:
        """Un contexte de départ."""
        ...

    def release(self, context: Context) -> None:
        """Le contexte ne servira plus."""
        ...

    def tokenize(self, text: str) -> list[int]:
        """Les tokens d'un morceau de texte, sans token spécial ajouté ; avec
        cache : un même texte n'est en principe tokenisé qu'une fois (deux
        appels simultanés peuvent le faire tokeniser chacun)."""
        ...

    def detokenize(self, tokens: Sequence[int]) -> str:
        """Le texte de tokens, tokens spéciaux compris (traces, diagnostics)."""
        ...

    def chat_skeleton(
        self,
        options: dict[str, Any],
        end_token: str | None = None,
        reply_suffix: str | None = None,
    ) -> ChatSkeleton:
        """Les textes du gabarit de chat ; `options` : celles du gabarit
        (raisonnement désactivé, par exemple) ; `reply_suffix` : la suite qui
        prolonge le prompt de génération jusqu'au début de la réponse, si la
        fiche en déclare une (conception 7.3). Établit aussi le token de fin de
        tour, d'après le gabarit ou `end_token` (le texte du token, déclaré par
        la fiche) ; à appeler avant `generate`."""
        ...

    def score(
        self,
        context: Context,
        branches: Sequence[Sequence[int]],
        candidates: Sequence[int],
        deadline: Deadline,
        token: CancelToken,
    ) -> list[dict[int, float]]:
        """Pour chaque fin (tokens ajoutés au contexte), la probabilité de
        chaque token candidat au premier token de la réponse ; une seule
        requête pour toutes les fins. Le service peut y ajouter d'autres
        tokens (les plus probables, pour l'enregistrement d'une partie) :
        l'appelant ne lit que les candidats."""
        ...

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
        """Génère au plus `max_tokens` tokens à la suite du contexte prolongé
        de `suffix`. `constraint` : l'expression régulière que le texte
        produit doit suivre (le jeu de caractères autorisé), ou aucune."""
        ...


class TokenCache:
    """Le cache de tokenisation d'un adaptateur, sûr entre fils. Deux appels
    simultanés pour un même texte absent du cache le font tokeniser chacun :
    une requête de plus, sans effet sur le résultat."""

    def __init__(self, tokenize: Callable[[str], list[int]]) -> None:
        self._tokenize = tokenize
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[int, ...]] = {}

    def __call__(self, text: str) -> list[int]:
        with self._lock:
            cached = self._cache.get(text)
        if cached is None:
            cached = tuple(self._tokenize(text))
            with self._lock:
                self._cache[text] = cached
        return list(cached)

    def __len__(self) -> int:
        return len(self._cache)
