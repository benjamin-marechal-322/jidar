"""Données du modèle du transcript : participants, événements, annotations,
état du jeu et marqueur du présent."""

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
    LOCUTION = "locution"
    SILENCE = "silence"
    ASIDE_START = "aside_start"
    ASIDE_END = "aside_end"
    ASIDE_ADD_PARTICIPANT = "aside_add_participant"
    ASIDE_REMOVE_PARTICIPANT = "aside_remove_participant"
    SKIP = "skip"


class AnnotationType(Enum):
    HAND_RAISE = "hand_raise"
    HAND_LOWER = "lower_hand"
    ASIDE_REQUEST = "aside_request"
    ASIDE_REQUEST_CANCEL = "aside_request_cancel"
    DOCUMENT_GRANT = "document_grant"
    DOCUMENT_REVOKE = "document_revoke"


# Niveaux de révélation d'un aparté terminé pour les participants absents (I.8).
REVEAL_NONE = "none"
REVEAL_EVENT_ONLY = "event_only"
REVEAL_EVENT_AND_PARTICIPANTS = "event_and_participants"


@dataclass
class Annotation:
    """Annotation rattachée à un événement principal (I.2).

    La position de l'annotation — le tick qu'elle ferme, posée au point de
    coupure après ce tick — n'est pas un champ de l'objet : c'est la clé de
    la map `annotations` de l'événement. La position est un champ du
    rattachement (annotation, événement), pas de l'action elle-même (A.17).

    `content` est le contenu propre optionnel prévu par I.2 (« le cas
    échéant ») ; la présentation par défaut (phase 1) ne le consomme pas.
    """

    type: AnnotationType
    author: str
    visibility: frozenset[str]
    content: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass
class Document:
    id: str
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class GameState:
    """État du jeu (I.7, I.8, I.9, A.22) : mains levées, demandes d'aparté
    en attente, aparté en cours (ses participants) et accès aux documents
    (paires identifiant de document / participant).

    L'axe locution — silence / un autre parle / je parle (I.7) — n'est pas
    stocké : il est structurel, porté par le dernier événement du
    transcript. L'objet est immuable : chaque transition produit un nouvel
    état.
    """

    hands_raised: frozenset[str] = frozenset()
    aside_requests: frozenset[str] = frozenset()
    aside: frozenset[str] = frozenset()
    documents: frozenset[tuple[str, str]] = frozenset()


#: État initial du jeu : aucune main levée, aucune demande, aucun aparté,
#: aucun accès (A.22).
INITIAL_STATE = GameState()


@dataclass(frozen=True)
@total_ordering
class Marker:
    """Marqueur : une frontière d'un événement du transcript — le présent,
    le marqueur d'anticipation, un point de coupure.

    Vocabulaire : un **tick** est une portion atomique d'un événement,
    numérotée à partir de 0 ; une **frontière** est le moment entre deux
    ticks successifs, numérotée de 0 à la durée de l'événement — la
    frontière b est entre le tick b - 1 et le tick b (0 : le début de
    l'événement, `duration_ticks` : sa fin). `Marker(i, b)` est la
    frontière b de l'événement i : b ticks de l'événement i sont avant
    lui. Le marqueur de départ est `Marker(-1, 0)`.

    L'index est toujours exprimé dans l'espace du transcript : la réplique
    d'un participant est un préfixe dense du transcript (A.24) — un slot
    par événement, la position est l'index du transcript — et le marqueur
    du transcript s'applique à la réplique tel quel, sans conversion.

    L'ordre total est lexicographique sur (event_index, boundary) (A.19) :
    chaque événement ayant une durée d'au moins zéro tick — le slot SKIP
    (A.24) étant le cas d'égalité de frontière documenté — un marqueur
    strictement avant (lexicographiquement) n'a jamais un tick absolu
    supérieur ; le seul cas de tick absolu égal est la face précédente de la
    même frontière (fin de l'événement i et début de l'événement i + 1).
    """

    event_index: int
    boundary: int

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, Marker):
            return NotImplemented
        return (self.event_index, self.boundary) < (other.event_index, other.boundary)


@dataclass
class Event:
    """Événement principal du transcript (I.2).

    L'événement porte sa position et sa durée dans le transcript (A.19) :
    `start_tick` est le tick absolu de son début, stocké à l'insertion en
    O(1) — invariant par la discipline de pile (A.17) : toute mutation ne
    touche que le dernier événement, ou tronque le dernier événement gardé et
    supprime la suite ; `duration_ticks` est sa durée en ticks, unifiée pour
    tous les types : locution = nombre de ticks (= `len(cuts)`, A.20),
    silence = durée accumulée (strictement positive dès la création, A.19),
    événement instantané = un tick. Exception documentée (A.19, A.24) : le
    slot SKIP de la réplique (événement non porté) porte une durée de 0 —
    il n'est pas un contenu de partie, il n'entre pas dans la durée
    strictement positive et sa durée n'occupe pas la ligne de temps de la
    réplique. Le tick absolu d'un marqueur
    (event_index, boundary) est `start_tick + boundary` (`Transcript.absolute_tick`
    renvoie le `start_tick` de l'événement). Pour une locution, `cuts` sont
    les **bornes des ticks fermés** (A.20) : la dernière coupure est la fin
    du texte (`cuts[-1] == len(text)`, invariant) — un tick est fermé car
    `extend_locution` ne modifie jamais les ticks existants (A.17) ; le tick
    k (0-based) est borné à gauche par le début du texte (k = 0) ou
    `cuts[k-1]`, et à droite par `cuts[k]`. `payload` porte les données
    structurées propres au type d'événement (apartés : participants,
    reveal_level, …). `annotations` est une map ordonnée position (tick) ->
    annotations de ce tick : les clés sont strictement croissantes à
    l'insertion (une annotation se place sur le dernier tick, A.17), le
    dictionnaire est donc ordonné par position sans tri.

    `state` est l'état du jeu au début de l'événement (A.22, A.25) : posé
    à l'insertion par le cœur depuis son état courant, il est invariable
    ensuite — la discipline de pile (A.17) n'écrit qu'au dernier
    événement ou ne tronque pas la suite. C'est la mémoïsation de la déduction de l'I.7
    (« l'état … est déduit de la succession de ces événements ») : la
    validation des actions (A.22) et l'invariance par troncature la rendent
    prouvablement égale à l'état replié sur la séquence des événements.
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
    state: GameState = field(default_factory=GameState)

    @property
    def ticks(self) -> list[str]:
        """Segments entre bornes consécutives des ticks fermés (A.20) :
        `cuts` porte la fin du texte, plus de borne implicite."""
        if self.text is None:
            return []
        boundaries = [0, *self.cuts]
        return [self.text[a:b] for a, b in zip(boundaries, boundaries[1:])]

