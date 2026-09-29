from dataclasses import dataclass, field, replace
from enum import Enum
from functools import total_ordering
from typing import Any

from .cut_points import cut_points
from .normalization import NumberConverter, normalize, normalize_chunk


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
    """Marqueur du présent : index d'événement et tick.

    L'index est toujours exprimé dans l'espace du transcript : la réplique
    d'un participant est un préfixe dense du transcript (A.24) — un slot
    par événement, la position est l'index du transcript — et le marqueur
    du transcript s'applique à la réplique tel quel, sans conversion.

    L'ordre total est lexicographique sur (event_index, tick) (A.19) :
    chaque événement ayant une durée d'au moins un tick, un marqueur
    strictement avant (lexicographiquement) n'a jamais un tick absolu
    supérieur — le seul cas de tick absolu égal est la face précédente de la
    même frontière.
    """

    event_index: int
    tick: int

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, Marker):
            return NotImplemented
        return (self.event_index, self.tick) < (other.event_index, other.tick)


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
    événement instantané = un tick. Le tick absolu d'un marqueur
    (event_index, tick) est `start_tick + tick` (`Transcript.absolute_tick`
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


def _apply_event_state(state: GameState, event: Event) -> GameState:
    """Effets d'état de l'événement lui-même (A.22) : seuls les événements
    d'aparté modifient l'état — une locution ou un silence n'a pas d'effet
    propre (l'axe locution est structurel, porté par le dernier
    événement)."""
    if event.type is EventType.ASIDE_START:
        return replace(state, aside=frozenset(event.payload["participants"]))
    if event.type is EventType.ASIDE_ADD_PARTICIPANT:
        return replace(state, aside=state.aside | {event.payload["participant"]})
    if event.type is EventType.ASIDE_REMOVE_PARTICIPANT:
        return replace(state, aside=state.aside - {event.payload["participant"]})
    if event.type is EventType.ASIDE_END:
        return replace(state, aside=frozenset())
    return state


def _apply_annotation_state(state: GameState, annotation: Annotation) -> GameState:
    """Effets d'état d'une annotation (A.22) : mains (I.7), demandes
    d'aparté (I.7), accès aux documents (I.9)."""
    if annotation.type is AnnotationType.HAND_RAISE:
        return replace(state, hands_raised=state.hands_raised | {annotation.author})
    if annotation.type is AnnotationType.HAND_LOWER:
        return replace(state, hands_raised=state.hands_raised - {annotation.author})
    if annotation.type is AnnotationType.ASIDE_REQUEST:
        return replace(state, aside_requests=state.aside_requests | {annotation.author})
    if annotation.type is AnnotationType.ASIDE_REQUEST_CANCEL:
        return replace(
            state, aside_requests=state.aside_requests - {annotation.author}
        )
    if annotation.type in (AnnotationType.DOCUMENT_GRANT, AnnotationType.DOCUMENT_REVOKE):
        document_id = annotation.payload["document_id"]
        pairs = {
            (document_id, participant)
            for participant in annotation.payload["participants"]
        }
        if annotation.type is AnnotationType.DOCUMENT_GRANT:
            return replace(state, documents=state.documents | pairs)
        return replace(state, documents=state.documents - pairs)
    return state


def _event_tail_state(event: Event) -> GameState:
    """État à la queue de l'événement (A.22) : son état de début, plus
    l'effet de l'événement lui-même, puis ses annotations à l'ordre des
    ticks. Une locution ou un silence n'a pas d'effet propre ; un
    événement instantané ne porte pas d'annotation (A.8) — aucun ordre
    n'est ambigu.
    """
    state = _apply_event_state(event.state, event)
    for annotations in event.annotations.values():
        for annotation in annotations:
            state = _apply_annotation_state(state, annotation)
    return state


class TranscriptCore:
    """Cœur du transcript (A.24) : la structure et les opérations
    d'ajout/suppression, portées par le transcript moteur (`Transcript`)
    et par les répliques des participants.

    La structure : le répertoire des participants, les slots denses des
    événements — un slot par événement, **la position est l'index du
    transcript** —, les documents, le convertisseur de nombres. Le
    transcript moteur porte tous ses
    événements ; la réplique d'un participant ne porte que ceux que le
    moteur lui diffuse, un slot `None` par événement non porté
    (`skip_event`) — aucune donnée d'un événement non porté n'est stockée.

    Les opérations de données : ajout en queue (`add_event`,
    `add_locution`, `add_silence`, `add_annotation`, `add_document`),
    extension du dernier événement (`extend_locution`, `extend_silence`),
    troncature (`delete_after`), réservation d'un slot vide
    (`skip_event`). La discipline de pile (A.17) est structurelle : toute
    mutation ne touche que le dernier événement, ou tronque le dernier
    événement gardé et supprime la suite ; le préfixe gardé est invariant.

    Le cœur ne porte **ni présent, ni validation** : le présent partagé
    (`commit_to`, A.14), la validation des actions contre l'état (A.22)
    et la monotonie du commit (A.19) sont la couche moteur (`Transcript`).
    Le cœur porte **l'état de ses événements** (A.25) : l'état courant
    (`state`) est le repli O(1) des événements portés — sur le transcript
    moteur c'est l'état du monde (A.22), sur la réplique c'est l'état
    perçu par le participant (la part diffusée) ; chaque événement
    snapshot cet état à son insertion. La réplique ne porte pas non plus
    d'identification de participant ni de logique de visibilité : le
    moteur filtre avant d'appeler les participants (A.23, A.24).
    """

    def __init__(
        self,
        participants: list[Participant],
        number_converter: NumberConverter | None = None,
    ):
        self._participants: dict[str, Participant] = {p.id: p for p in participants}
        self._events: list[Event | None] = []
        self._documents: dict[str, Document] = {}
        self._number_converter = number_converter
        self._state: GameState = INITIAL_STATE

    @property
    def participants(self) -> dict[str, Participant]:
        return dict(self._participants)

    def participant(self, participant_id: str) -> Participant:
        return self._participants[participant_id]

    def game_master(self) -> Participant:
        for participant in self._participants.values():
            if participant.role is ParticipantRole.GAME_MASTER:
                return participant
        raise LookupError("aucun MJ déclaré")

    @property
    def all_participant_ids(self) -> frozenset[str]:
        return frozenset(self._participants)

    @property
    def events(self) -> list[Event | None]:
        return list(self._events)

    def event(self, event_index: int) -> Event:
        return self._events[event_index]

    @property
    def state(self) -> GameState:
        """État du jeu courant porté par le cœur — l'état de ses
        événements (A.25) : après le dernier événement porté et ses
        annotations. `INITIAL_STATE` si le cœur ne porte aucun
        événement."""
        return self._state

    def __len__(self) -> int:
        return len(self._events)

    def event_tick_count(self, event: Event) -> int:
        """Nombre de ticks occupés par un événement : sa durée stockée
        (A.19) — locution : nombre de ticks, silence : durée accumulée,
        autres types : un tick. O(1)."""
        return event.duration_ticks

    def absolute_tick(self, event_index: int) -> int:
        """Tick absolu au début d'un événement : stocké à l'insertion,
        invariant par la discipline de pile (A.19). Sur la réplique, la
        ligne de temps est celle de la réplique — la somme des durées des
        événements portés (A.24). O(1)."""
        return self._events[event_index].start_tick

    def _resolve_visibility(self, visibility: frozenset[str] | None) -> frozenset[str]:
        return self.all_participant_ids if visibility is None else visibility

    def _next_start_tick(self) -> int:
        """Tick absolu du début du prochain événement ajouté (A.19) : la
        somme des durées des événements portés avant lui — 0 si le cœur est
        vide. Un slot vide (événement non porté, A.24) ne porte pas de
        durée : sur la réplique, la ligne de temps est celle de la
        réplique."""
        for slot in reversed(self._events):
            if slot is not None:
                return slot.start_tick + slot.duration_ticks
        return 0

    def add_event(
        self,
        type: EventType,
        *,
        visibility: frozenset[str] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> Event:
        """Ajoute un événement principal instantané (apartés) à données
        plates.

        Les locutions passent par `add_locution`, qui ajoute la
        normalisation et le calcul des points de coupure. Les silences
        passent par `add_silence` (durée initiale strictement positive,
        A.19) : un événement sans durée est inexprimable. L'état du jeu au
        début de l'événement est snapshot depuis l'état du cœur (A.25) ;
        la validation de l'état (I.8, A.22) est un point de la couche
        moteur.
        """
        if type is EventType.SILENCE:
            raise ValueError(
                "les silences passent par add_silence (durée initiale strictement positive)"
            )
        event = Event(
            type=type,
            visibility=self._resolve_visibility(visibility),
            start_tick=self._next_start_tick(),
            duration_ticks=1,
            payload=dict(payload or {}),
            state=self._state,
        )
        self._events.append(event)
        self._state = _apply_event_state(self._state, event)
        return event

    def add_locution(
        self,
        speaker: str,
        raw_text: str,
        *,
        visibility: frozenset[str] | None = None,
    ) -> Event:
        """Ajoute une locution : normalise le texte et calcule les bornes
        des ticks fermés (A.20) — les points de coupure de la famille
        complète plus la fin du texte — avant insertion. Le texte peut être
        partiel : l'événement se prolonge par `extend_locution` tant qu'il
        est le dernier événement du cœur (production incrémentale,
        A.12/A.14/A.17).

        Le locuteur est validé par la couche qui le porte (le moteur,
        A.24) ; l'état au début de l'événement est snapshot depuis l'état
        du cœur (A.25) ; la normalisation et les coupures sont la donnée.
        """
        text = normalize(raw_text, number_converter=self._number_converter)
        if not text:
            raise ValueError("le texte doit être non vide")
        cuts = tuple(c.position for c in cut_points(text)) + (len(text),)
        event = Event(
            type=EventType.LOCUTION,
            visibility=self._resolve_visibility(visibility),
            start_tick=self._next_start_tick(),
            duration_ticks=len(cuts),
            speaker=speaker,
            text=text,
            cuts=cuts,
            state=self._state,
        )
        self._events.append(event)
        self._state = _apply_event_state(self._state, event)
        return event

    def extend_locution(self, raw_text: str) -> None:
        """Prolonge la dernière locution en cours de production
        incrémentale (A.12, A.17).

        Pas d'index d'événement : l'opération porte structurellement sur le
        dernier événement du cœur — opérer sur un événement non dernier est
        inexprimable (le moteur supprime d'abord le contenu qui suit,
        `delete_after`). Contrat de frontière de mot (A.17) : le texte brut
        commence par un espace — les chunks sont séparés sur des frontières
        de mot, un chunk ne se termine jamais sur un mot ou un numéro
        incomplet (le moteur tamponne le mot incomplet, phase 2). L'extension
        ne calcule que le nouveau chunk : le chunk normalisé est ajouté au
        texte normalisé, les points de coupure du chunk (décalés de la
        longueur du texte précédent) sont ajoutés aux coupures existantes,
        qui sont invariantes. Plus de base brute : rien n'est re-normalisé.
        Un texte tronqué ne finit jamais par un espace (aucun tick n'est un
        espace seul, A.18) : pas de cas de couture particulier. Les coupures
        sont seulement ajoutées (A.17) : la coupure finale de l'ancienne base
        (A.20) devient une coupure interne, et une nouvelle coupure finale
        ferme le nouveau dernier tick.
        """
        if not self._events:
            raise ValueError("le transcript est vide")
        if not raw_text.startswith(" "):
            raise ValueError("le texte d'extension doit commencer par un espace")
        event = self._events[-1]
        if event is None or event.type is not EventType.LOCUTION:
            raise ValueError("l'événement n'est pas une locution")
        chunk = normalize_chunk(
            raw_text, number_converter=self._number_converter, context=event.text
        )
        if not chunk:
            raise ValueError("le texte doit être non vide")
        new_part = " " + chunk
        end = len(event.text)
        # la coupure finale existante (à `end`, A.20) couvre le point de
        # couture : on n'ajoute que les coupures du chunk strictement après
        # elle, puis la nouvelle coupure finale — le cas particulier
        # « texte précédent se termine par une ponctuation » de l'A.17 §2a
        # est couvert par la coupure finale (rétracté).
        positions = {end + point.position for point in cut_points(new_part) if point.position > 0}
        positions.add(end + len(new_part))
        event.cuts = event.cuts + tuple(sorted(positions))
        event.text = event.text + new_part
        event.duration_ticks = len(event.cuts)

    def add_silence(
        self,
        ticks: int,
        *,
        visibility: frozenset[str] | None = None,
    ) -> Event:
        """Ajoute un silence de durée initiale `ticks`, strictement positive
        (A.19) : la durée est le contenu de l'événement, comme le texte
        d'une locution — pas de silence sans durée, pas de « silence
        ouvert ». Elle s'accumule par `extend_silence` tant que
        l'événement est le dernier du cœur, figée ensuite
        (A.13/A.14/A.17). L'état au début de l'événement est snapshot
        depuis l'état du cœur (A.25)."""
        if ticks <= 0:
            raise ValueError("la durée initiale d'un silence doit être strictement positive")
        event = Event(
            type=EventType.SILENCE,
            visibility=self._resolve_visibility(visibility),
            start_tick=self._next_start_tick(),
            duration_ticks=ticks,
            state=self._state,
        )
        self._events.append(event)
        self._state = _apply_event_state(self._state, event)
        return event

    def extend_silence(self, ticks: int) -> None:
        """Accumule des ticks dans le dernier silence (A.13, A.17, A.19).

        La durée du silence — son contenu — s'accumule au fil du présent,
        comme le texte d'une locution (A.12) ; elle est strictement
        positive dès la création (A.19). Pas d'index d'événement :
        l'opération porte structurellement sur le dernier événement du
        cœur — opérer sur un événement non dernier est inexprimable (le
        moteur supprime d'abord le contenu qui suit, `delete_after`).
        """
        if not self._events:
            raise ValueError("le transcript est vide")
        if ticks <= 0:
            raise ValueError("l'incrément de durée doit être strictement positif")
        event = self._events[-1]
        if event is None or event.type is not EventType.SILENCE:
            raise ValueError("l'événement n'est pas un silence")
        event.duration_ticks += ticks

    def skip_event(self) -> None:
        """Réserve le slot d'un événement que le cœur ne porte pas
        (événement invisible de la réplique, A.24) : la réplique reste
        dense — la position est l'index du transcript, le marqueur de
        troncature du transcript (III.2) s'applique tel quel. Aucun
        contenu n'est stocké."""
        self._events.append(None)

    def add_annotation(
        self,
        type: AnnotationType,
        author: str,
        visibility: frozenset[str],
        content: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> Annotation:
        """Rattache une annotation au dernier événement du cœur, sur son
        dernier tick (I.2, A.17).

        La position est dérivée du dernier tick — l'index k (0-based) du
        tick que l'annotation ferme, posé à sa borne droite `cuts[k]`
        (locution, A.20) ou à `duration_ticks - 1` (silence, durée
        strictement positive, A.19) : la clé de la map `annotations`.
        La validation de l'état (I.7, I.9, A.22), le contrôle de la
        visibilité et la référence de document sont des points de la couche
        moteur ; l'attachement et l'effet d'état (A.25) sont la donnée.
        """
        if not self._events:
            raise ValueError("le transcript est vide")
        event = self._events[-1]
        if event is None or event.type not in (EventType.LOCUTION, EventType.SILENCE):
            raise ValueError("une annotation ne se rattache qu'à une locution ou à un silence")
        position = event.duration_ticks - 1
        annotation = Annotation(
            type=type,
            author=author,
            visibility=visibility,
            content=content,
            payload=dict(payload or {}),
        )
        event.annotations.setdefault(position, []).append(annotation)
        self._state = _apply_annotation_state(self._state, annotation)
        return annotation

    def delete_after(self, marker: Marker) -> None:
        """Supprime tout ce qui suit le marqueur (A.14) — la troncature à la
        queue : l'événement contenant le marqueur est tronqué à son tick
        (texte, coupures, annotations, durée du silence) ou supprimé si le
        marqueur est à son début, et les événements suivants sont
        supprimés. La discipline de pile (A.17) : le préfixe gardé est
        invariant.

        Le marqueur est celui du transcript (III.2) : il s'applique tel
        quel à la réplique (A.24) — un marqueur au-delà de la queue du cœur
        le laisse inchangé (le cœur est entièrement avant la coupure), un
        marqueur sur un slot vide tronque la suite sans toucher au slot.
        Les bornes absolues sont contrôlées avant le no-op de queue : un
        marqueur mal formé au-delà de la queue est toujours refusé.
        """
        if marker.tick < 0 or marker.event_index < -1:
            raise ValueError("marqueur hors du transcript")
        if marker.event_index == -1 and marker.tick != 0:
            raise ValueError("marqueur hors du transcript")
        if marker.event_index >= len(self._events):
            return
        _validate_marker(marker, self)
        index, tick = marker.event_index, marker.tick
        kept_from = 0 if index == -1 else index
        if index >= 0:
            if tick > 0:
                self._truncate_event_to_tick(index, tick)
                kept_from = index + 1
        self._events = self._events[:kept_from]
        # l'état est replié une fois, depuis le dernier événement porté
        # gardé (annotations déjà filtrées par la troncature) — un slot
        # vide ne porte pas d'état (A.25).
        for slot in reversed(self._events):
            if slot is not None:
                self._state = _event_tail_state(slot)
                return
        self._state = INITIAL_STATE

    def _truncate_event_to_tick(self, event_index: int, tick: int) -> None:
        """Tronque un événement au tick donné : texte et coupures d'une
        locution (A.17), durée d'un silence. Les annotations du tick coupé
        et au-delà sont jetées : une annotation est conservée si et seulement
        si son tick k est strictement inférieur au nombre de ticks gardés.
        La durée gardée reste strictement positive (tick 0 supprime
        l'événement entier, A.19). Un slot vide n'a rien à tronquer :
        no-op."""
        event = self._events[event_index]
        if event is None:
            return
        if event.type is EventType.LOCUTION:
            # tick 1..duration (tick 0 supprime l'événement) ; la borne du
            # tick `tick` est `cuts[tick-1]` (A.20).
            event.text = event.text[: event.cuts[tick - 1]]
            event.cuts = event.cuts[:tick]
            event.duration_ticks = tick
        elif event.type is EventType.SILENCE:
            event.duration_ticks = tick
        event.annotations = {k: v for k, v in event.annotations.items() if k < tick}

    def add_document(self, document: Document) -> None:
        self._documents[document.id] = document

    @property
    def documents(self) -> dict[str, Document]:
        return dict(self._documents)

    def document(self, document_id: str) -> Document:
        return self._documents[document_id]


def _validate_marker(marker: Marker, core: TranscriptCore) -> None:
    """Contrôle de portée d'un marqueur (A.19) : l'index dans
    `[-1, len)`, le tick dans la durée de l'événement porté. Un slot vide
    (`None`) ne porte pas de durée : le marqueur du transcript, valide sur
    le transcript moteur, s'applique à la réplique tel quel (III.2, A.24)."""
    if marker.tick < 0 or marker.event_index < -1 or marker.event_index >= len(core):
        raise ValueError("marqueur hors du transcript")
    if marker.event_index == -1 and marker.tick != 0:
        raise ValueError("marqueur hors du transcript")
    if marker.event_index >= 0:
        event = core.event(marker.event_index)
        if event is not None and marker.tick > event.duration_ticks:
            raise ValueError("marqueur au-delà du contenu de l'événement")


class Transcript:
    """Le transcript de la partie (I.2) : la séquence d'événements du monde
    partagé, et la couche moteur qui le fait vivre (A.24).

    Une seule séquence porte le passé (avant le présent), l'événement en
    cours (tranché au présent) et le futur anticipé (au-delà du présent) —
    A.14. Le présent partagé (`present`) est la frontière : le préfixe
    commité est immuable et alimente les répliques ; la zone spéculative
    est extensible (`extend_locution`, `extend_silence`) et supprimable
    (`delete_after`). Le présent avance par `commit_to` (monotone au sens
    de l'ordre lexicographique des marqueurs, A.19). Chaque événement porte
    son tick absolu de début (`start_tick`) et sa durée (`duration_ticks`,
    strictement positive), tous deux stockés à l'insertion et invariants par
    la discipline de pile (A.17/A.19). Le transcript porte l'état du jeu
    courant (`state`, A.22, A.25) — le repli de ses événements, porté par
    le cœur : chaque événement snapshot l'état à son début, et la
    validation des actions (A.22) s'exerce sur l'état courant.

    La structure, les opérations de données et l'état porté par les
    événements (A.25) sont le **cœur** (`TranscriptCore`, A.24) : la
    couche moteur y ajoute le présent partagé et les validations — la
    validation des actions contre l'état (A.22), la monotonie du commit
    (A.19), le refus de supprimer du contenu commité (`delete_after`).
    Les répliques des participants sont des instances pures du cœur.
    """

    def __init__(
        self,
        participants: list[Participant],
        number_converter: NumberConverter | None = None,
    ):
        ids = [p.id for p in participants]
        if len(ids) != len(set(ids)):
            raise ValueError("identifiants de participants en double")
        game_masters = [p for p in participants if p.role is ParticipantRole.GAME_MASTER]
        if len(game_masters) != 1:
            raise ValueError("chaque partie possède exactement un MJ")
        self._core = TranscriptCore(participants, number_converter)
        self._present: Marker = Marker(event_index=-1, tick=0)

    @property
    def present(self) -> Marker:
        """Le présent partagé : frontière entre le passé commité et le futur
        anticipé (A.14). Effet interne du transcript (A.23) : il décide ce
        que le moteur diffuse aux répliques."""
        return self._present

    @property
    def state(self) -> GameState:
        """État du jeu courant — après le dernier événement et ses
        annotations (A.22) : l'état auquel la prochaine action s'exerce.
        Porté par le cœur (A.25) — l'état du monde : le transcript moteur
        porte tous ses événements. `INITIAL_STATE` s'il est vide."""
        return self._core.state

    @property
    def participants(self) -> dict[str, Participant]:
        return self._core.participants

    def participant(self, participant_id: str) -> Participant:
        return self._core.participant(participant_id)

    def game_master(self) -> Participant:
        return self._core.game_master()

    @property
    def all_participant_ids(self) -> frozenset[str]:
        return self._core.all_participant_ids

    @property
    def events(self) -> list[Event]:
        return self._core.events

    def event(self, event_index: int) -> Event:
        return self._core.event(event_index)

    def __len__(self) -> int:
        return len(self._core)

    def event_tick_count(self, event: Event) -> int:
        """Nombre de ticks occupés par un événement : sa durée stockée
        (A.19) — locution : nombre de ticks, silence : durée accumulée,
        autres types : un tick. O(1)."""
        return self._core.event_tick_count(event)

    def absolute_tick(self, event_index: int) -> int:
        """Tick absolu au début d'un événement : stocké à l'insertion,
        invariant par la discipline de pile (A.19) — utile au moteur pour le
        positionnement, le rejouement et le debug. O(1)."""
        return self._core.absolute_tick(event_index)

    def projects_to(self, event: Event, participant_id: str) -> bool:
        """Filtrage moteur (A.23, A.24) : la réplique de `participant_id`
        porte-t-elle l'événement — l'événement visible, ou l'`ASIDE_END`
        invisible à révélation non nulle (le marqueur de révélation est
        porté par toutes les répliques, I.8) ? Sinon le moteur réserve un
        slot vide sur la réplique (`skip_event`)."""
        if participant_id in event.visibility:
            return True
        if event.type is EventType.ASIDE_END:
            return event.payload.get("reveal_level", REVEAL_NONE) in (
                REVEAL_EVENT_ONLY,
                REVEAL_EVENT_AND_PARTICIPANTS,
            )
        return False

    def _validate_aside_start(self, payload: dict[str, Any]) -> None:
        """Contrôles d'un `ASIDE_START` (I.8, A.22) : pas d'aparté en cours
        (les apartés ne s'imbriquent pas), payload `participants` non vide,
        sans doublon, connu et incluant le MJ — le pilote fait partie de
        l'aparté qu'il déclenche."""
        if self.state.aside:
            raise ValueError(
                "un aparté est déjà en cours (les apartés ne s'imbriquent pas)"
            )
        participants = payload.get("participants")
        if not participants:
            raise ValueError("participants manquants dans le payload de l'aparté")
        if len(participants) != len(set(participants)):
            raise ValueError("participants dupliqués dans le payload de l'aparté")
        for participant_id in participants:
            if participant_id not in self.participants:
                raise ValueError(f"participant inconnu : {participant_id}")
        if self.game_master().id not in participants:
            raise ValueError("le MJ doit faire partie de l'aparté qu'il déclenche")

    def _validate_aside_member(
        self, payload: dict[str, Any], adding: bool
    ) -> None:
        """Contrôles d'un `ASIDE_ADD_PARTICIPANT` ou
        `ASIDE_REMOVE_PARTICIPANT` (I.8, A.22) : aparté en cours, payload
        `participant` connu — non membre à l'ajout, membre au retrait (et
        non le MJ : il ne peut pas se retirer de l'aparté qu'il pilote)."""
        if not self.state.aside:
            raise ValueError("aucun aparté en cours")
        participant_id = payload.get("participant")
        if not participant_id:
            raise ValueError("participant manquant dans le payload de l'aparté")
        if participant_id not in self.participants:
            raise ValueError(f"participant inconnu : {participant_id}")
        in_aside = participant_id in self.state.aside
        if adding == in_aside:
            message = (
                "le participant est déjà dans l'aparté"
                if adding
                else "le participant n'est pas dans l'aparté"
            )
            raise ValueError(message)
        if not adding and participant_id == self.game_master().id:
            raise ValueError("le MJ ne peut pas se retirer de l'aparté qu'il pilote")

    def _validate_annotation_state(
        self, type: AnnotationType, author: str, payload: dict[str, Any]
    ) -> None:
        """Contrôles d'état d'une annotation (I.7, I.9, A.22) : une action
        contradictoire avec l'état courant est refusée — jamais lever une
        main déjà levée ni baisser une main baissée ; une demande d'aparté
        est joueur uniquement, sans demande en attente en double, et son
        annulation suppose une demande en attente ; un octroi de document ne
        se fait pas en double, une révocation suppose l'accès (les
        destinataires sont présents, non vides et connus). L'arbitrage des
        actions concurrentes (I.6) reste un point du moteur."""
        state = self.state
        if type is AnnotationType.HAND_RAISE:
            if author in state.hands_raised:
                raise ValueError("la main est déjà levée")
        elif type is AnnotationType.HAND_LOWER:
            if author not in state.hands_raised:
                raise ValueError("la main est déjà baissée")
        elif type is AnnotationType.ASIDE_REQUEST:
            if self.participant(author).role is not ParticipantRole.PLAYER:
                raise ValueError("la demande d'aparté est réservée aux joueurs")
            if author in state.aside_requests:
                raise ValueError("une demande d'aparté est déjà en attente")
        elif type is AnnotationType.ASIDE_REQUEST_CANCEL:
            if author not in state.aside_requests:
                raise ValueError("aucune demande d'aparté en attente")
        elif type in (AnnotationType.DOCUMENT_GRANT, AnnotationType.DOCUMENT_REVOKE):
            participants = payload.get("participants")
            if not participants:
                raise ValueError(
                    "participants manquants dans le payload du document"
                )
            for participant_id in participants:
                if participant_id not in self.participants:
                    raise ValueError(f"participant inconnu : {participant_id}")
            pairs = {
                (payload["document_id"], participant_id)
                for participant_id in participants
            }
            if type is AnnotationType.DOCUMENT_GRANT and pairs & state.documents:
                raise ValueError("le document est déjà remis à ce participant")
            if type is AnnotationType.DOCUMENT_REVOKE and not pairs <= state.documents:
                raise ValueError("le document n'est pas remis à ce participant")

    def add_event(
        self,
        type: EventType,
        *,
        visibility: frozenset[str] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> Event:
        """Ajoute un événement principal à données plates (apartés).

        Les locutions passent par `add_locution`, qui ajoute la validation du
        locuteur, la normalisation et le calcul des points de coupure. Les
        silences passent par `add_silence` (durée initiale strictement
        positive, A.19) : un silence sans durée est inexprimable.

        Valide l'état (I.8, A.22) : un `ASIDE_START` suppose qu'aucun aparté
        n'est en cours (les apartés ne s'imbriquent pas) et un payload
        `participants` non vide, sans doublon, connu et incluant le MJ ; un
        ajout ou un retrait suppose un aparté en cours et un payload
        `participant` connu — non membre à l'ajout, membre au retrait (et
        non le MJ : il ne peut pas se retirer de l'aparté qu'il pilote) ; un
        `ASIDE_END` suppose un aparté en cours. Le cœur effectue l'ajout
        et snapshot l'état courant (A.25).
        """
        payload = dict(payload or {})
        if type is EventType.ASIDE_START:
            self._validate_aside_start(payload)
        elif type is EventType.ASIDE_ADD_PARTICIPANT:
            self._validate_aside_member(payload, adding=True)
        elif type is EventType.ASIDE_REMOVE_PARTICIPANT:
            self._validate_aside_member(payload, adding=False)
        elif type is EventType.ASIDE_END:
            if not self.state.aside:
                raise ValueError("aucun aparté en cours")
        return self._core.add_event(
            type, visibility=visibility, payload=payload
        )

    def add_locution(
        self,
        speaker: str,
        raw_text: str,
        *,
        visibility: frozenset[str] | None = None,
    ) -> Event:
        """Ajoute une locution : normalise le texte et calcule les bornes des
        ticks fermés (A.20) — les points de coupure de la famille complète
        plus la fin du texte — avant insertion. Le texte peut être partiel :
        l'événement se prolonge par `extend_locution` tant qu'il est le
        dernier événement du transcript (production incrémentale,
        A.12/A.14/A.17). Le cœur effectue la normalisation et l'ajout et
        snapshot l'état courant (A.25)."""
        if speaker not in self.participants:
            raise ValueError(f"participant inconnu : {speaker}")
        return self._core.add_locution(
            speaker, raw_text, visibility=visibility
        )

    def extend_locution(self, raw_text: str) -> None:
        """Prolonge la dernière locution du transcript en cours de production
        incrémentale (A.12, A.17).

        Pas d'index d'événement : l'opération porte structurellement sur le
        dernier événement du transcript — opérer sur un événement non dernier
        est inexprimable (le moteur supprime d'abord le contenu qui suit,
        `delete_after`). Contrat de frontière de mot (A.17) : le texte brut
        commence par un espace — les chunks sont séparés sur des frontières
        de mot, un chunk ne se termine jamais sur un mot ou un numéro
        incomplet (le moteur tamponne le mot incomplet, phase 2). L'extension
        ne calcule que le nouveau chunk : le chunk normalisé est ajouté au
        texte normalisé, les points de coupure du chunk (décalés de la
        longueur du texte précédent) sont ajoutés aux coupures existantes,
        qui sont invariantes. Plus de base brute : rien n'est re-normalisé.
        Un texte tronqué ne finit jamais par un espace (aucun tick n'est un
        espace seul, A.18) : pas de cas de couture particulier. Les coupures
        sont seulement ajoutées (A.17) : la coupure finale de l'ancienne base
        (A.20) devient une coupure interne, et une nouvelle coupure finale
        ferme le nouveau dernier tick.
        """
        self._core.extend_locution(raw_text)

    def add_silence(self, ticks: int, visibility: frozenset[str] | None = None) -> Event:
        """Ajoute un silence de durée initiale `ticks`, strictement positive
        (A.19) : la durée est le contenu de l'événement, comme le texte d'une
        locution — pas de silence sans durée, pas de « silence ouvert ».
        Elle s'accumule par `extend_silence` tant que l'événement est le
        dernier du transcript, figée ensuite (A.13/A.14/A.17). Le cœur
        effectue l'ajout et snapshot l'état courant (A.25)."""
        return self._core.add_silence(ticks, visibility=visibility)

    def extend_silence(self, ticks: int) -> None:
        """Accumule des ticks dans le dernier silence du transcript (A.13,
        A.17, A.19).

        La durée du silence — son contenu — s'accumule au fil du présent,
        comme le texte d'une locution (A.12) ; elle est strictement positive
        dès la création (A.19). Pas d'index d'événement :
        l'opération porte structurellement sur le dernier événement du
        transcript — opérer sur un événement non dernier est inexprimable
        (le moteur supprime d'abord le contenu qui suit, `delete_after`).
        """
        self._core.extend_silence(ticks)

    def commit_to(self, marker: Marker) -> None:
        """Avance le présent partagé sur un marqueur (A.14) : tout ce qui
        précède devient le passé immuable.

        Monotone au sens de l'ordre lexicographique des marqueurs (A.19) :
        chaque événement ayant une durée d'au moins un tick, un marqueur
        strictement avant le présent n'a jamais un tick absolu supérieur —
        le présent ne recule jamais. Le seul cas de tick absolu égal est la
        ré-expression en arrière de la même frontière (la face précédente de
        l'instant) : elle est rejetée. Le marqueur doit pointer dans le
        contenu existant.
        """
        _validate_marker(marker, self._core)
        if marker < self._present:
            raise ValueError("le présent ne recule pas")
        self._present = Marker(marker.event_index, marker.tick)

    def delete_after(self, marker: Marker) -> None:
        """Supprime tout ce qui suit le marqueur (A.14).

        L'événement contenant le marqueur est tronqué à son tick — ou
        supprimé si le marqueur est à son début — et les événements suivants
        sont supprimés, avec leurs annotations au-delà de la coupure. Le
        marqueur doit être au présent ou après (ordre lexicographique,
        A.19) : on ne supprime jamais du contenu commité. C'est l'opération
        d'interruption (I.4) et de jet de la spéculation (III.3).

        Le repli d'état est O(1) (A.22) : les snapshots du préfixe gardé
        sont invariants (A.17) — l'état courant est replié une fois depuis
        le snapshot du dernier événement gardé plus ses effets (annotations
        déjà filtrées) ; une action jetée par la coupure perd son effet.
        La troncature de la donnée est celle du cœur (A.24).
        """
        _validate_marker(marker, self._core)
        if marker < self._present:
            raise ValueError("on ne supprime pas du contenu commité")
        self._core.delete_after(marker)
        # Le présent, s'il pointait sur un événement supprimé, est réexprimé
        # à la même position absolue : la fin de l'événement précédent.
        kept = len(self._core)
        if self._present.event_index >= kept:
            end = kept - 1
            self._present = (
                Marker(end, self._core.event_tick_count(self._core.event(end)))
                if end >= 0
                else Marker(event_index=-1, tick=0)
            )

    def add_annotation(
        self,
        type: AnnotationType,
        author: str,
        visibility: frozenset[str],
        content: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> Annotation:
        """Rattache une annotation au dernier événement du transcript, sur
        son dernier tick (I.2, A.17).

        Pas d'index d'événement ni de position : l'annotation porte
        structurellement sur le dernier événement du transcript, et la
        position est dérivée de son dernier tick — l'index k (0-based) du
        tick que l'annotation ferme, posé à sa borne droite `cuts[k]`
        (locution, A.20) ou à `duration_ticks - 1` (silence, durée
        strictement positive, A.19). La position n'est pas un champ de
        l'annotation : c'est la clé de la map `annotations`. Une
        action à un instant invalide tout ce qui suit — la suite de la
        locution intègre l'annotation (I.4) — : le moteur supprime d'abord le
        contenu qui suit le tick d'insertion (`delete_after`) puis ajoute
        l'annotation en bout de transcript (obligation du moteur, phase 2).
        Plusieurs annotations peuvent partager la même position (I.2 :
        annotations parallèles) ; le module n'impose aucune borne au nombre
        d'annotations par position (l'arbitrage des actions concurrentes est
        un point du moteur, A.17).

        Valide l'état (I.7, I.9, A.22) : jamais lever une main déjà levée ni
        baisser une main baissée ; une demande d'aparté est joueur
        uniquement, sans demande en attente en double, et son annulation
        suppose une demande en attente ; un octroi de document ne se fait
        pas en double, une révocation suppose l'accès, les destinataires
        étant présents, non vides et connus. L'attachement (position
        dérivée du dernier tick) est celui du cœur (A.24).
        """
        if len(self._core) == 0:
            raise ValueError("le transcript est vide")
        event = self._core.event(len(self._core) - 1)
        if event.type not in (EventType.LOCUTION, EventType.SILENCE):
            raise ValueError("une annotation ne se rattache qu'à une locution ou à un silence")
        if author not in self.participants:
            raise ValueError(f"participant inconnu : {author}")
        if author not in visibility:
            raise ValueError("l'auteur d'une annotation doit la percevoir")
        if not visibility <= event.visibility:
            raise ValueError("la visibilité d'une annotation ne dépasse pas celle de son événement")
        if type in (AnnotationType.DOCUMENT_GRANT, AnnotationType.DOCUMENT_REVOKE):
            # l'annotation référence un document enregistré (I.2) : contrôle à
            # l'ajout, pas une KeyError au rendu.
            if (payload or {}).get("document_id") not in self._core.documents:
                raise ValueError("document_id manquant ou document non enregistré")
        self._validate_annotation_state(type, author, dict(payload or {}))
        return self._core.add_annotation(
            type, author, visibility, content=content, payload=payload
        )

    def add_document(self, document: Document) -> None:
        self._core.add_document(document)

    @property
    def documents(self) -> dict[str, Document]:
        return self._core.documents

    def document(self, document_id: str) -> Document:
        return self._core.document(document_id)
