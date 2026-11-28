"""Cœur du transcript (conception 2.7) : l'état du jeu (conception 2.6),
les opérations de données sur du contenu canonique (`TranscriptCore`,
conception 2.4) et le préfixe d'un événement (`event_prefix`)."""

from copy import deepcopy
from dataclasses import replace
from typing import Any

from .entities import (
    INITIAL_STATE,
    Annotation,
    AnnotationType,
    Document,
    EndCause,
    Event,
    EventEnd,
    EventType,
    GameState,
    Marker,
    Participant,
    ParticipantRole,
)


def _apply_event_state(state: GameState, event: Event) -> GameState:
    """Effet d'état propre d'un événement : seuls les événements d'aparté
    en ont un. L'ajout d'un participant et la fin d'un aparté peuvent porter
    l'état des mains du monde (`hands_raised` du payload) : l'effet l'adopte
    — sans effet sur l'état du monde, il remet à jour l'état perçu d'une
    copie qui a manqué des changements de main pendant l'aparté (spec I.8,
    conception 2.6)."""
    match event.type:
        case EventType.ASIDE_START:
            return replace(state, aside=frozenset(event.payload["participants"]))
        case EventType.ASIDE_ADD_PARTICIPANT:
            state = replace(state, aside=state.aside | {event.payload["participant"]})
            return _sync_hands(state, event)
        case EventType.ASIDE_REMOVE_PARTICIPANT:
            return replace(state, aside=state.aside - {event.payload["participant"]})
        case EventType.ASIDE_END:
            return _sync_hands(replace(state, aside=frozenset()), event)
        case _:
            return state


def _sync_hands(state: GameState, event: Event) -> GameState:
    """Adopte l'état des mains du monde porté par l'événement, s'il en
    porte un."""
    if "hands_raised" not in event.payload:
        return state
    return replace(state, hands_raised=frozenset(event.payload["hands_raised"]))


def _apply_annotation_state(state: GameState, annotation: Annotation) -> GameState:
    """Effet d'état d'une annotation : mains, demandes d'aparté, accès aux
    documents."""
    author = annotation.author
    match annotation.type:
        case AnnotationType.HAND_RAISE:
            return replace(state, hands_raised=state.hands_raised | {author})
        case AnnotationType.HAND_LOWER:
            return replace(state, hands_raised=state.hands_raised - {author})
        case AnnotationType.ASIDE_REQUEST:
            return replace(state, aside_requests=state.aside_requests | {author})
        case AnnotationType.ASIDE_REQUEST_CANCEL:
            return replace(state, aside_requests=state.aside_requests - {author})
        case AnnotationType.DOCUMENT_GRANT:
            return replace(state, documents=state.documents | _document_pairs(annotation))
        case AnnotationType.DOCUMENT_REVOKE:
            return replace(state, documents=state.documents - _document_pairs(annotation))


def _document_pairs(annotation: Annotation) -> set[tuple[str, str]]:
    """Les accès (document, participant) qu'un octroi ou une révocation
    concerne."""
    document_id = annotation.payload["document_id"]
    return {(document_id, participant) for participant in annotation.payload["participants"]}


def _event_tail_state(event: Event) -> GameState:
    """État à la fin d'un événement : son état de début, son effet propre,
    puis ses annotations dans l'ordre des ticks."""
    state = _apply_event_state(event.state, event)
    for annotations in event.annotations.values():
        for annotation in annotations:
            state = _apply_annotation_state(state, annotation)
    return state


def _check_part_cuts(cuts: tuple[int, ...], text: str) -> None:
    """Invariants des bornes des ticks d'une partie de texte ajoutée à une
    locution (conception 2.1, 2.3) : non vides, strictement croissantes, la
    première dans le texte, la dernière à la fin du texte. Leur contenu (les
    points de coupure du texte) est la responsabilité du transcript du
    moteur : le cœur ne recalcule rien."""
    if not cuts:
        raise ValueError("les coupures d'une locution doivent être non vides")
    if not all(a < b for a, b in zip(cuts, cuts[1:])):
        raise ValueError("les coupures doivent être strictement croissantes")
    if cuts[0] < 1:
        raise ValueError("la première coupure doit être dans le texte")
    if cuts[-1] != len(text):
        raise ValueError("la coupure finale doit fermer le texte")


#: Les événements instantanés, ajoutés par `add_event`.
_ASIDE_EVENT_TYPES = frozenset(
    {
        EventType.ASIDE_START,
        EventType.ASIDE_END,
        EventType.ASIDE_ADD_PARTICIPANT,
        EventType.ASIDE_REMOVE_PARTICIPANT,
    }
)


def _prefix_fields(event: Event, boundary: int) -> dict[str, Any]:
    """Ce que deviennent les champs d'un événement réduit à ses `boundary`
    premiers ticks, de 1 à sa durée (conception 2.4) : texte et bornes d'une
    locution, durée, annotations des ticks avant la frontière ; un événement
    raccourci perd sa fin, gardé entier il la garde."""
    fields: dict[str, Any] = {
        "duration_ticks": boundary,
        "annotations": {k: v for k, v in event.annotations.items() if k < boundary},
        "end": event.end if boundary == event.duration_ticks else None,
    }
    if event.type is EventType.LOCUTION:
        # la frontière `boundary` est la fin du tick `boundary - 1`
        fields["text"] = event.text[: event.cuts[boundary - 1]]
        fields["cuts"] = event.cuts[:boundary]
    return fields


def event_prefix(event: Event, boundary: int) -> Event:
    """Copie de l'événement réduite à ses `boundary` premiers ticks, comme
    une troncature au marqueur (conception 2.4) ; entière si la frontière
    atteint sa durée. L'événement d'origine est inchangé. Une locution ou
    un silence se réduit à un tick au moins ; un événement d'aparté,
    instantané, ne se réduit pas."""
    if boundary >= event.duration_ticks:
        return replace(event, annotations=dict(event.annotations))
    if boundary < 1 or event.type not in (EventType.LOCUTION, EventType.SILENCE):
        raise ValueError(f"frontière {boundary} invalide pour un préfixe de {event.type}")
    return replace(event, **_prefix_fields(event, boundary))


def is_word_boundary(event: Event, boundary: int) -> bool:
    """La frontière `boundary` d'une locution est-elle entre deux mots
    (famille restreinte, spec I.4) : au début du texte (après le tick
    d'ouverture), suivie d'une espace sécable, ou à la fin du texte ?"""
    position = event.cuts[boundary - 1] if boundary else 0
    return position in (0, len(event.text)) or event.text[position] == " "


class TranscriptCore:
    """Cœur du transcript (conception 2.7), partagé par le transcript du
    moteur (`Transcript`) et par les copies des participants.

    Il porte le répertoire des participants, les slots des événements (un
    par événement du transcript, à son index) et les documents, et offre
    les opérations de données de la conception 2.4 : ajout en queue
    (`add_event`, `add_locution`, `add_silence`, `add_annotation`,
    `add_document`), prolongement du dernier événement (`extend_locution`,
    `extend_silence`), fin du dernier événement (`end_event`), retrait
    d'une annotation de la dernière frontière (`remove_annotation`),
    troncature (`delete_after`) et slot d'un événement
    non porté (`skip_event`, copies seulement). Les locutions sont reçues
    en contenu canonique (conception 2.3) : le cœur ne normalise ni ne
    découpe.

    Il garde ses propres données : les payloads et les documents qu'il
    reçoit sont copiés, si bien que deux cœurs ne partagent rien, même
    quand ils ont reçu la même opération (conception 2.7).

    Il porte l'état de ses événements (`state`, conception 2.6) : l'état du
    monde pour le transcript du moteur, l'état perçu pour une copie. Il ne
    porte ni présent, ni validation, ni logique de visibilité : c'est la
    transcript du moteur (`Transcript`) et le moteur.
    """

    def __init__(self, participants: list[Participant]):
        self._participants: dict[str, Participant] = {p.id: p for p in participants}
        self._events: list[Event] = []
        self._documents: dict[str, Document] = {}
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
    def events(self) -> list[Event]:
        return list(self._events)

    def event(self, event_index: int) -> Event:
        return self._events[event_index]

    @property
    def state(self) -> GameState:
        """L'état courant : après le dernier événement porté et ses
        annotations ; `INITIAL_STATE` si le cœur est vide."""
        return self._state

    def state_at(self, marker: Marker) -> GameState:
        """L'état au marqueur (conception 2.6) : l'état de début de
        l'événement plus les annotations des ticks avant la frontière.

        Domaine : celui de `validate_marker`. `(-1, 0)` donne
        `INITIAL_STATE` ; `(i, 0)` l'état de début de l'événement i ;
        `(i, durée)` son état de fin. Sur un slot `SKIP`, seul `(i, 0)` est
        valide.
        """
        self.validate_marker(marker)
        i, t = marker.event_index, marker.boundary
        if i < 0:
            return INITIAL_STATE
        event = self._events[i]
        if t == 0:
            return event.state
        if t > event.duration_ticks:
            raise ValueError("marqueur au-delà du contenu de l'événement")
        if t == event.duration_ticks:
            return _event_tail_state(event)
        state = event.state
        for tick, annotations in event.annotations.items():
            if tick < t:
                for annotation in annotations:
                    state = _apply_annotation_state(state, annotation)
        return state

    def validate_marker(self, marker: Marker) -> None:
        """Contrôle de portée d'un marqueur : l'index dans `[-1, len)`, la
        frontière dans la durée de l'événement — sauf sur un slot `SKIP`,
        où toute frontière est acceptée (un marqueur valide sur le
        transcript du moteur s'applique à la copie)."""
        index, boundary = marker.event_index, marker.boundary
        if boundary < 0 or index < -1 or index >= len(self._events):
            raise ValueError("marqueur hors du transcript")
        if index == -1 and boundary != 0:
            raise ValueError("marqueur hors du transcript")
        if index >= 0:
            event = self._events[index]
            if event.type is not EventType.SKIP and boundary > event.duration_ticks:
                raise ValueError("marqueur au-delà du contenu de l'événement")

    def __len__(self) -> int:
        return len(self._events)

    def absolute_tick(self, event_index: int) -> int:
        """Tick absolu du début de l'événement (`start_tick`). Sur une copie,
        la ligne de temps est celle des événements qu'elle porte."""
        return self._events[event_index].start_tick

    def _resolve_visibility(self, visibility: frozenset[str] | None) -> frozenset[str]:
        return self.all_participant_ids if visibility is None else visibility

    def _next_start_tick(self) -> int:
        """Tick absolu du début du prochain événement : la fin du dernier."""
        if not self._events:
            return 0
        return self._events[-1].start_tick + self._events[-1].duration_ticks

    def add_event(
        self,
        type: EventType,
        *,
        visibility: frozenset[str] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> Event:
        """Ajoute un événement d'aparté (un tick). Les locutions passent par
        `add_locution`, les silences par `add_silence`."""
        if type not in _ASIDE_EVENT_TYPES:
            raise ValueError(f"pas un événement d'aparté : {type}")
        event = Event(
            type=type,
            visibility=self._resolve_visibility(visibility),
            start_tick=self._next_start_tick(),
            duration_ticks=1,
            payload=deepcopy(payload) if payload else {},
            state=self._state,
        )
        self._events.append(event)
        self._state = _apply_event_state(self._state, event)
        return event

    def add_locution(
        self,
        speaker: str,
        *,
        visibility: frozenset[str] | None = None,
    ) -> Event:
        """Ouvre une locution : son tick d'ouverture, sans texte (spec I.3,
        conception 2.1). Son texte vient par `extend_locution`, tant qu'elle
        est le dernier événement."""
        event = Event(
            type=EventType.LOCUTION,
            visibility=self._resolve_visibility(visibility),
            start_tick=self._next_start_tick(),
            duration_ticks=1,
            speaker=speaker,
            text="",
            cuts=(0,),
            state=self._state,
        )
        self._events.append(event)
        self._state = _apply_event_state(self._state, event)
        return event

    def extend_locution(self, text: str, cuts: tuple[int, ...]) -> None:
        """Prolonge la dernière locution par une partie canonique : son texte
        et ses bornes, exprimées dans l'espace de la partie (conception 2.3).

        Les ticks existants ne changent pas : l'ancienne borne finale devient
        une borne interne, et les bornes de la partie sont ajoutées décalées
        de la longueur du texte existant. La partie peut ne pas commencer par
        une espace : la diffusion tick par tick prolonge une copie d'un tick
        à la fois, au milieu d'un mot compris (conception 3.4)."""
        if not self._events:
            raise ValueError("le transcript est vide")
        if not text:
            raise ValueError("le texte doit être non vide")
        event = self._events[-1]
        if event.type is not EventType.LOCUTION:
            raise ValueError("l'événement n'est pas une locution")
        if event.end is not None:
            raise ValueError("la locution est terminée")
        _check_part_cuts(cuts, text)
        end = len(event.text)
        event.cuts = event.cuts + tuple(end + p for p in cuts)
        event.text = event.text + text
        event.duration_ticks = len(event.cuts)

    def add_silence(
        self,
        ticks: int,
        *,
        visibility: frozenset[str] | None = None,
    ) -> Event:
        """Ajoute un silence : son tick d'ouverture, suivi de `ticks ≥ 0`
        ticks de silence (spec I.3) ; il se prolonge par `extend_silence`
        tant qu'il est le dernier événement."""
        if ticks < 0:
            raise ValueError("un silence ne compte pas de ticks négatifs")
        event = Event(
            type=EventType.SILENCE,
            visibility=self._resolve_visibility(visibility),
            start_tick=self._next_start_tick(),
            duration_ticks=1 + ticks,
            state=self._state,
        )
        self._events.append(event)
        self._state = _apply_event_state(self._state, event)
        return event

    def extend_silence(self, ticks: int) -> None:
        """Prolonge le dernier événement, un silence, de `ticks` ticks
        (strictement positif)."""
        if not self._events:
            raise ValueError("le transcript est vide")
        if ticks <= 0:
            raise ValueError("l'incrément de durée doit être strictement positif")
        event = self._events[-1]
        if event.type is not EventType.SILENCE:
            raise ValueError("l'événement n'est pas un silence")
        if event.end is not None:
            raise ValueError("le silence est terminé")
        event.duration_ticks += ticks

    def end_event(self, cause: EndCause, author: str) -> EventEnd:
        """Fixe la fin du dernier événement, une locution ou un silence qui
        n'en a pas encore (spec I.2, conception 2.4). Les contrôles d'auteur
        sont ceux du transcript du moteur."""
        if not self._events:
            raise ValueError("le transcript est vide")
        event = self._events[-1]
        if event.type not in (EventType.LOCUTION, EventType.SILENCE):
            raise ValueError("seuls une locution ou un silence portent une fin")
        if event.end is not None:
            raise ValueError("l'événement est déjà terminé")
        event.end = EventEnd(cause, author)
        return event.end

    def rewind_to(self, marker: Marker) -> None:
        """Ramène le cœur à l'instant d'une décision au marqueur (spec III.2,
        conception 4.7) : ce qui le suit est supprimé (`delete_after`), et
        ce qui s'y joue aussi — les annotations qui ferment cette frontière,
        la fin de l'événement —, qu'une décision à cette frontière ne voit
        pas : le dernier événement reste ouvert."""
        self.delete_after(marker)
        if not self._events or self._events[-1].type is EventType.SKIP:
            return
        event = self._events[-1]
        for annotation in reversed(event.annotations.get(event.duration_ticks - 1, [])[:]):
            self.remove_annotation(annotation.type, annotation.author)
        self.remove_end()

    def remove_end(self) -> EventEnd | None:
        """Retire la fin du dernier événement, et la renvoie (conception
        2.4) : une coupure à sa frontière de fin la remplace. Rien si la
        copie ne la porte pas (son dernier slot est un `SKIP`, ou
        l'événement n'a pas de fin)."""
        if not self._events:
            return None
        event = self._events[-1]
        end, event.end = event.end, None
        return end

    def skip_event(self) -> None:
        """Ajoute le slot d'un événement que la copie ne porte pas
        (conception 2.7) : un événement `SKIP` de durée 0, sans données, qui
        mémorise l'état perçu à cet instant. La copie garde ainsi un slot par
        événement du transcript. Le transcript du moteur n'en contient
        jamais."""
        self._events.append(
            Event(
                type=EventType.SKIP,
                visibility=frozenset(),
                start_tick=self._next_start_tick(),
                duration_ticks=0,
                state=self._state,
            )
        )

    def add_annotation(
        self,
        type: AnnotationType,
        author: str,
        visibility: frozenset[str],
        content: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> Annotation:
        """Rattache une annotation au dernier tick du dernier événement, une
        locution ou un silence (conception 2.5) ; applique son effet
        d'état. Les contrôles (auteur, visibilité, état) sont ceux du
        transcript du moteur."""
        if not self._events:
            raise ValueError("le transcript est vide")
        event = self._events[-1]
        if event.type not in (EventType.LOCUTION, EventType.SILENCE):
            raise ValueError("une annotation ne se rattache qu'à une locution ou à un silence")
        position = event.duration_ticks - 1
        annotation = Annotation(
            type=type,
            author=author,
            visibility=visibility,
            content=content,
            payload=deepcopy(payload) if payload else {},
        )
        event.annotations.setdefault(position, []).append(annotation)
        self._state = _apply_annotation_state(self._state, annotation)
        return annotation

    def remove_annotation(self, type: AnnotationType, author: str) -> Annotation | None:
        """Retire de la dernière frontière, au sommet de la pile, la dernière
        annotation de ce type et de cet auteur (conception 2.4), et replie
        l'état. Renvoie l'annotation retirée ; rien si la copie ne la porte
        pas — elle ne la voyait pas, ou son dernier slot est un `SKIP`."""
        if not self._events:
            return None
        event = self._events[-1]
        if event.type not in (EventType.LOCUTION, EventType.SILENCE):
            return None
        position = event.duration_ticks - 1
        annotations = event.annotations.get(position, [])
        for index in reversed(range(len(annotations))):
            if annotations[index].type is type and annotations[index].author == author:
                removed = annotations.pop(index)
                if not annotations:
                    del event.annotations[position]
                self._state = _event_tail_state(event)
                return removed
        return None

    def delete_after(self, marker: Marker) -> None:
        """Supprime tout ce qui suit le marqueur (conception 2.4) :
        l'événement qui le contient est tronqué à sa frontière — ou supprimé
        si le marqueur est à son début — et les événements suivants sont
        supprimés. L'état est replié depuis le dernier slot gardé.

        Un marqueur au-delà de la fin du cœur le laisse inchangé (une copie
        peut être plus courte que le transcript) ; un marqueur mal formé est
        refusé. Sur un slot `SKIP`, il n'y a rien à tronquer : le slot est
        gardé si le marqueur n'est pas à son début.
        """
        if marker.event_index >= len(self._events) and marker.boundary >= 0:
            return
        self.validate_marker(marker)
        index, tick = marker.event_index, marker.boundary
        kept_from = 0 if index == -1 else index
        if index >= 0:
            if tick > 0:
                self._truncate_event_to_tick(index, tick)
                kept_from = index + 1
        self._events = self._events[:kept_from]
        # l'état est replié depuis le dernier slot gardé (ses annotations
        # sont déjà filtrées par la troncature)
        if self._events:
            self._state = _event_tail_state(self._events[-1])
        else:
            self._state = INITIAL_STATE

    def _truncate_event_to_tick(self, event_index: int, tick: int) -> None:
        """Tronque en place un événement à la frontière `tick` (≥ 1), selon
        `_prefix_fields` : un événement raccourci redevient le dernier, en
        cours. Rien à faire sur un slot `SKIP`."""
        event = self._events[event_index]
        if event.type is EventType.SKIP:
            return
        for name, value in _prefix_fields(event, tick).items():
            setattr(event, name, value)

    def add_document(self, document: Document) -> None:
        """Enregistre une copie du document ; son identifiant doit être
        libre."""
        if document.id in self._documents:
            raise ValueError(f"document déjà enregistré : {document.id}")
        self._documents[document.id] = deepcopy(document)

    @property
    def documents(self) -> dict[str, Document]:
        return dict(self._documents)

    def document(self, document_id: str) -> Document:
        return self._documents[document_id]
