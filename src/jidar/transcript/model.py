from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from .cut_points import cut_points
from .normalization import NumberConverter, normalize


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
    """Annotation rattachée à une locution (offset dans le texte) ou à un
    silence (offset en ticks depuis le début du silence), spec I.2.

    `content` est le contenu propre optionnel prévu par I.2 (« le cas échéant ») ;
    la présentation par défaut (phase 1) ne le consomme pas.
    """

    type: AnnotationType
    author: str
    visibility: frozenset[str]
    position: int
    content: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass
class Document:
    id: str
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Marker:
    """Marqueur du présent : index d'événement et tick.

    L'index est exprimé dans l'espace de la structure porteuse : le transcript
    pour le moteur, la vue projetée pour une `ParticipantView`.
    """

    event_index: int
    tick: int


@dataclass
class Event:
    """Événement principal du transcript (I.2).

    La position d'un événement dans le transcript est le couple
    (numéro d'événement, tick dans l'événement) — le marqueur de III.2 :
    aucun horodatage absolu n'est stocké, il se dérive
    (`Transcript.absolute_tick`). `duration_ticks` est la durée du silence en
    ticks : 0 dès la création, puis accumulée par `Transcript.extend_silence` ;
    la durée est figée quand le présent dépasse strictement l'événement
    (A.13/A.14/A.15). Les autres types dérivent
    leur durée de leur contenu (locution : points de coupure ; événement
    instantané : un tick). `payload` porte les données
    structurées propres au type d'événement (apartés : participants,
    reveal_level, …).
    """

    type: EventType
    visibility: frozenset[str]
    duration_ticks: int | None = None
    speaker: str | None = None
    text: str | None = None
    cuts: tuple[int, ...] = ()
    payload: dict[str, Any] = field(default_factory=dict)
    annotations: list[Annotation] = field(default_factory=list)

    @property
    def ticks(self) -> list[str]:
        if self.text is None:
            return []
        boundaries = [0, *self.cuts, len(self.text)]
        return [self.text[a:b] for a, b in zip(boundaries, boundaries[1:]) if a != b]


class Transcript:
    """Le transcript de la partie (I.2) : la séquence d'événements du monde
    partagé.

    Une seule séquence porte le passé (avant le présent), l'événement en
    cours (tranché au présent) et le futur anticipé (au-delà du présent) —
    A.14. Le présent partagé (`present`) est la frontière : le préfixe
    commité est immuable et alimente prompts et vues ; la zone spéculative
    est extensible (`extend_locution`, `extend_silence`) et supprimable
    (`delete_after`). Le présent avance par `commit_to` (monotone).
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
        self._participants: dict[str, Participant] = {p.id: p for p in participants}
        self._events: list[Event] = []
        self._raw_texts: dict[int, str] = {}
        self._documents: dict[str, Document] = {}
        self._number_converter = number_converter
        self._present: Marker = Marker(event_index=-1, tick=0)

    @property
    def present(self) -> Marker:
        """Le présent partagé : frontière entre le passé commité et le futur
        anticipé (A.14)."""
        return self._present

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
    def events(self) -> list[Event]:
        return list(self._events)

    def event(self, event_index: int) -> Event:
        return self._events[event_index]

    def __len__(self) -> int:
        return len(self._events)

    def event_tick_count(self, event: Event) -> int:
        """Nombre de ticks occupés par un événement : durée intrinsèque au
        contenu (locution), durée accumulée (silence : 0 tant qu'aucune
        extension), un tick sinon."""
        if event.type is EventType.LOCUTION:
            return len(event.ticks)
        if event.type is EventType.SILENCE:
            return event.duration_ticks or 0
        return 1

    def absolute_tick(self, event_index: int) -> int:
        """Tick absolu au début d'un événement : somme des durées des
        événements précédents. Quantité dérivée, jamais stockée (amendements
        I.1/I.5) — utile au moteur pour le positionnement, le rejouement et
        le debug."""
        return sum(self.event_tick_count(e) for e in self._events[:event_index])

    def _resolve_visibility(self, visibility: frozenset[str] | None) -> frozenset[str]:
        return self.all_participant_ids if visibility is None else visibility

    def _absolute(self, marker: Marker) -> int:
        """Position absolue (en ticks) d'un marqueur dans le transcript."""
        if marker.event_index == -1:
            return 0
        return self.absolute_tick(marker.event_index) + marker.tick

    def _reject_append_after_zero_silence(self) -> None:
        """Un silence sans durée est la frontière de production : il doit
        rester le dernier événement du transcript — la simulation a fixé sa
        durée pour positionner tout événement suivant (A.15)."""
        if self._events and self._events[-1].duration_ticks == 0:
            raise ValueError("on n'ajoute pas d'événement après un silence sans durée")

    def _event_frozen(self, event_index: int) -> bool:
        """Un événement est gelé quand le présent l'a strictement dépassé
        (A.14/A.15) : son contenu appartient au passé. À la frontière exacte
        (présent == fin de l'événement), il reste extensible — c'est la
        frontière de production (III.1)."""
        event = self._events[event_index]
        end = self.absolute_tick(event_index) + self.event_tick_count(event)
        return self._absolute(self._present) > end

    def add_event(
        self,
        type: EventType,
        *,
        visibility: frozenset[str] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> Event:
        """Ajoute un événement principal à données plates (silence, apartés).

        Les locutions passent par `add_locution`, qui ajoute la validation du
        locuteur, la normalisation et le calcul des points de coupure. Le
        transcript ne peut se terminer par un silence sans durée (A.15).
        """
        self._reject_append_after_zero_silence()
        event = Event(
            type=type,
            visibility=self._resolve_visibility(visibility),
            duration_ticks=0 if type is EventType.SILENCE else None,
            payload=dict(payload or {}),
        )
        self._events.append(event)
        return event

    def add_locution(
        self,
        speaker: str,
        raw_text: str,
        *,
        visibility: frozenset[str] | None = None,
    ) -> Event:
        """Ajoute une locution : normalise le texte et calcule les points de
        coupure (famille complète) avant insertion. Le texte peut être partiel
        : l'événement se prolonge par `extend_locution` tant que le présent
        ne l'a pas dépassé
        (production incrémentale, A.12/A.14/A.15)."""
        if speaker not in self._participants:
            raise ValueError(f"participant inconnu : {speaker}")
        text = normalize(raw_text, number_converter=self._number_converter)
        if not text:
            raise ValueError("le texte doit être non vide")
        self._reject_append_after_zero_silence()
        cuts = tuple(c.position for c in cut_points(text))
        event = Event(
            type=EventType.LOCUTION,
            visibility=self._resolve_visibility(visibility),
            speaker=speaker,
            text=text,
            cuts=cuts,
        )
        self._events.append(event)
        self._raw_texts[len(self._events) - 1] = raw_text
        return event

    def extend_locution(self, event_index: int, raw_text: str) -> None:
        """Prolonge une locution en cours de production incrémentale (A.12).

        Le texte brut cumulé est re-normalisé et ses points de coupure
        recalculés en une passe sur le texte complet : un numéro ou un mot
        coupé entre deux extensions est reconstruit. L'événement doit être
        dans la zone de production : le présent ne l'a pas encore dépassé
        (A.14/A.15).
        """
        if not raw_text:
            raise ValueError("le texte doit être non vide")
        event = self._events[event_index]
        if event.type is not EventType.LOCUTION:
            raise ValueError("l'événement n'est pas une locution")
        if self._event_frozen(event_index):
            raise ValueError("l'événement est gelé par le présent")
        raw = self._raw_texts[event_index] + raw_text
        self._raw_texts[event_index] = raw
        text = normalize(raw, number_converter=self._number_converter)
        event.text = text
        event.cuts = tuple(c.position for c in cut_points(text))

    def add_silence(self, visibility: frozenset[str] | None = None) -> Event:
        """Ajoute un silence : la durée démarre à 0 et s'accumule par
        `extend_silence` ; elle est figée quand le présent dépasse strictement
        l'événement (A.13/A.14/A.15)."""
        return self.add_event(EventType.SILENCE, visibility=visibility)

    def extend_silence(self, event_index: int, ticks: int) -> None:
        """Accumule des ticks dans un silence en cours de production (A.13).

        La durée du silence — son contenu — s'accumule au fil du présent,
        comme le texte d'une locution (A.12). L'événement doit être dans la
        zone de production : le présent ne l'a pas encore dépassé (A.14/A.15).
        """
        if ticks <= 0:
            raise ValueError("l'incrément de durée doit être strictement positif")
        event = self._events[event_index]
        if event.type is not EventType.SILENCE:
            raise ValueError("l'événement n'est pas un silence")
        if self._event_frozen(event_index):
            raise ValueError("l'événement est gelé par le présent")
        event.duration_ticks = (event.duration_ticks or 0) + ticks

    def commit_to(self, marker: Marker) -> None:
        """Avance le présent partagé sur un marqueur (A.14) : tout ce qui
        précède devient le passé immuable.

        Monotone : le présent ne recule pas. Le marqueur doit pointer dans le
        contenu existant. Le passé ne peut contenir de silence sans durée :
        un tel silence est toujours le dernier événement du transcript
        (frontière de production), il ne peut donc jamais être traversé
        (A.15).
        """
        if marker.tick < 0 or marker.event_index < -1 or marker.event_index >= len(self._events):
            raise ValueError("marqueur hors du transcript")
        if marker.event_index == -1 and marker.tick != 0:
            raise ValueError("marqueur hors du transcript")
        if marker.event_index >= 0:
            event = self._events[marker.event_index]
            if marker.tick > self.event_tick_count(event):
                raise ValueError("marqueur au-delà du contenu de l'événement")
        if self._absolute(marker) < self._absolute(self._present):
            raise ValueError("le présent ne recule pas")
        self._present = Marker(marker.event_index, marker.tick)

    def delete_after(self, marker: Marker) -> None:
        """Supprime tout ce qui suit le marqueur (A.14).

        L'événement contenant le marqueur est tronqué à son tick — ou
        supprimé si le marqueur est à son début — et les événements suivants
        sont supprimés, avec leurs annotations au-delà de la coupure. Le
        marqueur doit être au présent ou après : on ne supprime jamais du
        contenu commité. C'est l'opération d'interruption (I.4) et de jet de
        la spéculation (III.3).
        """
        if marker.tick < 0 or marker.event_index < -1 or marker.event_index >= len(self._events):
            raise ValueError("marqueur hors du transcript")
        if marker.event_index == -1 and marker.tick != 0:
            raise ValueError("marqueur hors du transcript")
        if self._absolute(marker) < self._absolute(self._present):
            raise ValueError("on ne supprime pas du contenu commité")
        index, tick = marker.event_index, marker.tick
        kept_from = 0 if index == -1 else index
        if index >= 0:
            if tick > self.event_tick_count(self._events[index]):
                raise ValueError("marqueur au-delà du contenu de l'événement")
            if tick > 0:
                self._truncate_event_to_tick(index, tick)
                kept_from = index + 1
        self._events = self._events[:kept_from]
        self._raw_texts = {i: r for i, r in self._raw_texts.items() if i < kept_from}
        # Le présent, s'il pointait sur un événement supprimé, est réexprimé
        # à la même position absolue : la fin de l'événement précédent.
        if self._present.event_index >= kept_from:
            end = kept_from - 1
            self._present = (
                Marker(end, self.event_tick_count(self._events[end])) if end >= 0
                else Marker(event_index=-1, tick=0)
            )

    def _truncate_event_to_tick(self, event_index: int, tick: int) -> None:
        """Tronque un événement au tick donné : texte et coupures d'une
        locution (la base brute devient le texte tronqué — A.14), durée d'un
        silence. Les annotations au-delà de la coupure sont jetées."""
        event = self._events[event_index]
        if event.type is EventType.LOCUTION:
            boundaries = [0, *event.cuts, len(event.text)]
            boundary = boundaries[tick] if tick <= len(event.cuts) else len(event.text)
            event.text = event.text[:boundary]
            event.cuts = tuple(c.position for c in cut_points(event.text))
            event.annotations = [a for a in event.annotations if a.position <= boundary]
            self._raw_texts[event_index] = event.text
        elif event.type is EventType.SILENCE:
            event.duration_ticks = tick

    def add_annotation(self, event_index: int, annotation: Annotation) -> None:
        event = self._events[event_index]
        if event.type not in (EventType.LOCUTION, EventType.SILENCE):
            raise ValueError("une annotation ne se rattache qu'à une locution ou à un silence")
        if annotation.author not in self._participants:
            raise ValueError(f"participant inconnu : {annotation.author}")
        if annotation.author not in annotation.visibility:
            raise ValueError("l'auteur d'une annotation doit la percevoir")
        if not annotation.visibility <= event.visibility:
            raise ValueError("la visibilité d'une annotation ne dépasse pas celle de son événement")
        if annotation.type in (AnnotationType.DOCUMENT_GRANT, AnnotationType.DOCUMENT_REVOKE):
            # l'annotation référence un document enregistré (I.2) : contrôle à
            # l'ajout, pas une KeyError au rendu.
            if annotation.payload.get("document_id") not in self._documents:
                raise ValueError("document_id manquant ou document non enregistré")
        if event.type is EventType.LOCUTION:
            if not 0 <= annotation.position < len(event.text):
                raise ValueError("position d'annotation hors du texte de la locution")
        else:
            if annotation.position < 0:
                raise ValueError("position d'annotation négative dans le silence")
            if annotation.position >= event.duration_ticks:
                raise ValueError("position d'annotation hors du silence")
        self._events[event_index].annotations.append(annotation)

    def add_document(self, document: Document) -> None:
        self._documents[document.id] = document

    @property
    def documents(self) -> dict[str, Document]:
        return dict(self._documents)

    def document(self, document_id: str) -> Document:
        return self._documents[document_id]
