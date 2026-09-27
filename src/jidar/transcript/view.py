from dataclasses import dataclass, field

from .model import (
    REVEAL_EVENT_AND_PARTICIPANTS,
    REVEAL_EVENT_ONLY,
    REVEAL_NONE,
    Annotation,
    Event,
    EventType,
    Marker,
    Participant,
    Transcript,
)


@dataclass
class ProjectedEvent:
    event: Event
    visible_annotations: list[Annotation] = field(default_factory=list)
    projected_ticks: int | None = None
    reveal_level: str | None = None


class ParticipantView:
    """Projection structurelle append-only du transcript pour un participant.

    Seuls les événements/annotations visibles par le participant sont projetés,
    et le moteur n'y projette que du contenu commité : le présent partagé du
    transcript borne le présent du participant (A.14).
    La vue grandit par ajout en fin (contrainte KV cache, spec III.6) ; la seule
    exception est la troncature au marqueur de présent, qui modélise une coupure
    de locution (spec I.4).

    Les index d'événement (marqueur, troncature, lecture) sont exprimés dans
    l'espace de la vue — index du projeté — et non dans celui du transcript :
    les événements invisibles n'y occupent pas de place.
    """

    def __init__(self, transcript: Transcript, participant_id: str):
        self._transcript = transcript
        self._participant_id = participant_id
        self._participant = transcript.participant(participant_id)
        self._events: list[ProjectedEvent] = []
        self._marker = Marker(event_index=-1, tick=0)

    @property
    def transcript(self) -> Transcript:
        return self._transcript

    @property
    def participant(self) -> Participant:
        return self._participant

    @property
    def events(self) -> list[ProjectedEvent]:
        return list(self._events)

    def marker(self) -> Marker:
        return self._marker

    def is_visible(self, visibility: frozenset[str]) -> bool:
        return self._participant_id in visibility

    def apply_event(self, event_index: int) -> bool:
        """Projette un événement principal. Renvoie False s'il est invisible.

        Un absent d'un aparté ne perçoit rien en temps réel (spec I.8) : seul
        l'événement de fin d'aparté peut lui projeter un marqueur de révélation.
        """
        event = self._transcript.event(event_index)
        if self.is_visible(event.visibility):
            annotations = [a for a in event.annotations if self.is_visible(a.visibility)]
            annotations.sort(key=lambda a: (a.position, a.author))
            projected_ticks = len(event.ticks) if event.type is EventType.LOCUTION else None
            self._events.append(ProjectedEvent(event, annotations, projected_ticks))
            marker_tick = event.duration_ticks if event.duration_ticks is not None else 0
            self._marker = Marker(len(self._events) - 1, marker_tick)
            return True
        if event.type is EventType.ASIDE_END:
            level = event.payload.get("reveal_level", REVEAL_NONE)
            if level in (REVEAL_EVENT_ONLY, REVEAL_EVENT_AND_PARTICIPANTS):
                self._events.append(ProjectedEvent(event, [], None, reveal_level=level))
                self._marker = Marker(len(self._events) - 1, 0)
                return True
        return False

    def extend_locution(self, up_to_tick: int) -> None:
        projected = self._events[-1]
        event = projected.event
        if event.type is not EventType.LOCUTION:
            raise ValueError("le dernier événement projeté n'est pas une locution")
        total = len(event.ticks)
        if not 0 <= up_to_tick <= total:
            raise ValueError("nombre de ticks hors de la locution")
        projected.projected_ticks = up_to_tick
        self._marker = Marker(len(self._events) - 1, up_to_tick)

    def advance_silence(self, up_to_tick: int) -> None:
        projected = self._events[-1]
        event = projected.event
        if event.type is not EventType.SILENCE:
            raise ValueError("le dernier événement projeté n'est pas un silence")
        if up_to_tick < 0:
            raise ValueError("nombre de ticks négatif")
        if event.duration_ticks is not None and up_to_tick > event.duration_ticks:
            raise ValueError("le silence est déjà terminé")
        self._marker = Marker(len(self._events) - 1, up_to_tick)

    def truncate_to(self, marker: Marker) -> None:
        """Coupure : tronque la locution au marqueur de présent et jette les
        annotations situées au-delà (texte non encore diffusé, spec I.4)."""
        index, tick = marker.event_index, marker.tick
        projected = self._events[index]
        event = projected.event
        if event.type is not EventType.LOCUTION:
            raise ValueError("l'événement n'est pas une locution")
        total = len(event.ticks)
        if not 0 <= tick <= total:
            raise ValueError("nombre de ticks hors de la locution")
        boundaries = [0, *event.cuts, len(event.text)]
        boundary = boundaries[tick] if tick <= len(event.cuts) else len(event.text)
        projected.projected_ticks = tick
        projected.visible_annotations = [
            a for a in projected.visible_annotations if a.position <= boundary
        ]
        self._marker = marker

    def locution_text_up_to(self, event_index: int) -> str:
        projected = self._events[event_index]
        event = projected.event
        if event.type is not EventType.LOCUTION:
            raise ValueError("l'événement n'est pas une locution")
        ticks_count = projected.projected_ticks
        if ticks_count is None or ticks_count >= len(event.ticks):
            return event.text
        boundaries = [0, *event.cuts, len(event.text)]
        return event.text[: boundaries[ticks_count]]

    def silence_elapsed_ticks(self, event_index: int) -> int:
        """Ticks écoulés d'un silence : le présent (marqueur) tant que le
        silence est ouvert — dernier événement du transcript —, la durée
        finale une fois gelé par l'événement suivant (A.13)."""
        projected = self._events[event_index]
        event = projected.event
        if event.type is not EventType.SILENCE:
            raise ValueError("l'événement n'est pas un silence")
        if self._transcript.events[-1] is event:
            marker = self._marker
            if marker.event_index == event_index:
                return marker.tick
            return 0
        return event.duration_ticks
