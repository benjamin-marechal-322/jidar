"""Données du modèle du transcript : participants, événements, annotations,
état du jeu et marqueurs (conception 2.1)."""

from dataclasses import dataclass, field
from enum import Enum
from functools import total_ordering
from typing import Any


class ParticipantRole(Enum):
    GAME_MASTER = "game_master"
    PLAYER = "player"


@dataclass(frozen=True)
class Participant:
    id: str
    name: str
    role: ParticipantRole


class EventType(Enum):
    """Types d'événements principaux (spec I.2). `SKIP` est le slot d'un
    événement que la copie d'un participant ne porte pas (conception 2.7) ;
    le transcript du moteur n'en contient jamais."""

    LOCUTION = "locution"
    SILENCE = "silence"
    ASIDE_START = "aside_start"
    ASIDE_END = "aside_end"
    ASIDE_ADD_PARTICIPANT = "aside_add_participant"
    ASIDE_REMOVE_PARTICIPANT = "aside_remove_participant"
    SKIP = "skip"


class AnnotationType(Enum):
    HAND_RAISE = "hand_raise"
    HAND_LOWER = "hand_lower"
    ASIDE_REQUEST = "aside_request"
    ASIDE_REQUEST_CANCEL = "aside_request_cancel"
    DOCUMENT_GRANT = "document_grant"
    DOCUMENT_REVOKE = "document_revoke"


class EndCause(Enum):
    """Ce qui a terminé une locution ou un silence (spec I.2) : l'action,
    sous son identifiant de la spécification. `STOP_SPEAKING` est la seule
    fin naturelle — le locuteur a dit ce qu'il avait à dire ; toutes les
    autres interrompent une locution."""

    STOP_SPEAKING = "stop_speaking"
    START_SILENCE = "start_silence"
    TAKE_FLOOR = "take_floor"
    ASIDE_START = "aside_start"
    ASIDE_ADD = "aside_add"
    ASIDE_REMOVE = "aside_remove"
    ASIDE_END = "aside_end"


@dataclass(frozen=True)
class EventEnd:
    """La fin d'une locution ou d'un silence (spec I.2) : l'action qui l'a
    terminé, et son auteur."""

    cause: EndCause
    author: str


@dataclass
class Annotation:
    """Annotation rattachée à un événement principal (spec I.2,
    conception 2.5).

    L'annotation ne porte pas sa position : c'est l'événement qui la range,
    dans sa map `annotations`, sous l'index du tick qu'elle ferme.
    `content` est un contenu propre optionnel ; `payload` porte les données
    structurées (document et destinataires d'un octroi, …).
    """

    type: AnnotationType
    author: str
    visibility: frozenset[str]
    content: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass
class Document:
    """Document (spec I.9) : stocké à part, référencé par les annotations
    d'octroi et de révocation. Le titre affiché est `metadata["title"]`, à
    défaut l'identifiant."""

    id: str
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class GameState:
    """État du jeu (spec I.7, conception 2.6) : mains levées, demandes
    d'aparté en attente, aparté en cours (ses participants) et accès aux
    documents (paires identifiant de document / participant).

    L'axe locution n'est pas stocké : il se lit sur le dernier événement du
    transcript. L'objet est immuable : chaque transition produit un nouvel
    état.
    """

    hands_raised: frozenset[str] = frozenset()
    aside_requests: frozenset[str] = frozenset()
    aside: frozenset[str] = frozenset()
    documents: frozenset[tuple[str, str]] = frozenset()


#: État initial du jeu : aucune main levée, aucune demande, aucun aparté,
#: aucun accès.
INITIAL_STATE = GameState()


@dataclass(frozen=True)
@total_ordering
class Marker:
    """Marqueur : une frontière d'un événement du transcript — le présent,
    le marqueur d'anticipation, un point d'action (conception 1).

    Un tick est une portion atomique d'un événement, numérotée à partir de
    0 ; une frontière est le moment entre deux ticks successifs, numérotée
    de 0 à la durée de l'événement — la frontière b est entre le tick b - 1
    et le tick b. `Marker(i, b)` est la frontière b de l'événement i : b
    ticks de l'événement i sont avant lui. Le marqueur de départ est
    `Marker(-1, 0)`.

    L'index est celui du transcript : la copie d'un participant a un slot
    par événement du transcript (conception 2.7), un marqueur s'y applique
    tel quel.

    L'ordre est lexicographique sur `(event_index, boundary)`. La fin de
    l'événement i, `(i, durée)`, et le début de l'événement i + 1,
    `(i + 1, 0)`, désignent le même instant ; le second est
    lexicographiquement après.
    """

    event_index: int
    boundary: int

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, Marker):
            return NotImplemented
        return (self.event_index, self.boundary) < (other.event_index, other.boundary)


@dataclass
class Event:
    """Événement principal du transcript (spec I.2, conception 2.1).

    - `start_tick` : tick absolu de son début, posé à l'insertion ; le tick
      absolu du marqueur `(i, b)` est `start_tick + b`.
    - `duration_ticks` : durée en ticks, tick d'ouverture compris (spec
      I.3) — locution : 1 + ses ticks de texte (`len(cuts)`), silence :
      1 + ses ticks de silence, événement d'aparté : 1, slot `SKIP` : 0 ;
      au moins 1 pour tout autre événement.
    - `cuts` (locution) : les bornes des ticks — la fin de chaque tick ; la
      première, 0, est celle du tick d'ouverture, vide, la dernière la fin
      du texte (`cuts[-1] == len(text)`) ; le tick k ≥ 1 s'étend de
      `cuts[k-1]` à `cuts[k]`. Une locution sans texte : `text == ""`,
      `cuts == (0,)`.
    - `payload` : données propres au type (participants d'un aparté, …).
    - `annotations` : map ordonnée index du tick fermé -> annotations
      (conception 2.5) ; les clés sont croissantes par construction.
    - `end` (locution, silence) : sa fin (spec I.2) ; `None` tant qu'il
      dure.
    - `state` : état du jeu au début de l'événement (conception 2.6).

    `start_tick` et `state` sont posés une fois, à l'insertion : la
    discipline de pile (conception 2.4) ne réécrit jamais un événement
    gardé.
    """

    type: EventType
    visibility: frozenset[str]
    start_tick: int = 0
    duration_ticks: int = 1
    speaker: str | None = None
    text: str | None = None
    cuts: tuple[int, ...] = ()
    payload: dict[str, Any] = field(default_factory=dict)
    annotations: dict[int, list[Annotation]] = field(default_factory=dict)
    end: EventEnd | None = None
    state: GameState = field(default_factory=GameState)

    @property
    def ticks(self) -> list[str]:
        """Le texte de chaque tick d'une locution, le tick d'ouverture (vide)
        compris (liste vide pour un autre événement)."""
        if self.text is None:
            return []
        boundaries = [0, *self.cuts]
        return [self.text[a:b] for a, b in zip(boundaries, boundaries[1:])]
