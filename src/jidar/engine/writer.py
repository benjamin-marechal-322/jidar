"""L'écriture du transcript et sa transmission aux copies des participants
(conception 3.2)."""

from collections.abc import Callable, Sequence
from typing import Any

from jidar.participant.operation import ReplicaOperation, ReplicaOperationKind
from jidar.transcript import (
    Annotation,
    AnnotationType,
    EndCause,
    Event,
    EventEnd,
    EventType,
    Marker,
    Transcript,
)

from .signals import ApplyToSpeculative, Command

Kind = ReplicaOperationKind


class TranscriptWriter:
    """L'unique écrivain du transcript (conception 3.1).

    Chaque mutation est aussitôt transmise aux copies des participants
    spéculatifs, qui reçoivent le contenu dès qu'il est ajouté, futur
    anticipé compris, et les troncatures (conception 3.2). La voie
    réactive, elle, est diffusée tick par tick au rythme du présent
    (`tick_operations`).
    """

    def __init__(
        self,
        transcript: Transcript,
        speculative_ids: Sequence[str],
        emit: Callable[[Command], None],
    ):
        self._transcript = transcript
        self._speculative_ids = tuple(speculative_ids)
        self._emit = emit

    def add_locution(
        self, speaker: str, raw_text: str, visibility: frozenset[str] | None
    ) -> Event:
        event = self._transcript.add_locution(speaker, raw_text, visibility=visibility)
        self._send_new_event(
            event,
            ReplicaOperation(
                Kind.ADD_LOCUTION, (speaker, event.text, event.cuts, event.visibility)
            ),
        )
        return event

    def extend_locution(self, raw_text: str) -> None:
        text, cuts = self._transcript.extend_locution(raw_text)
        self._send_to_carriers(ReplicaOperation(Kind.EXTEND_LOCUTION, (text, cuts)))

    def extend_locution_canonical(self, text: str, cuts: tuple[int, ...]) -> None:
        self._transcript.extend_locution_canonical(text, cuts)
        self._send_to_carriers(ReplicaOperation(Kind.EXTEND_LOCUTION, (text, cuts)))

    def add_silence(self, ticks: int, visibility: frozenset[str] | None) -> Event:
        event = self._transcript.add_silence(ticks, visibility=visibility)
        self._send_new_event(
            event, ReplicaOperation(Kind.ADD_SILENCE, (ticks, event.visibility))
        )
        return event

    def add_aside_event(self, type: EventType, payload: dict[str, Any]) -> Event:
        """Un événement d'aparté, visible de tous ; l'état des mains d'un ajout
        ne va qu'au participant ajouté (conception 3.2)."""
        event = self._transcript.add_event(type, payload=payload)
        for participant_id in self._speculative_ids:
            operation = ReplicaOperation(
                Kind.ADD_EVENT, (type, event.visibility, event_payload(event, participant_id))
            )
            self._emit(ApplyToSpeculative(participant_id, operation))
        return event

    def extend_silence(self, ticks: int) -> None:
        self._transcript.extend_silence(ticks)
        self._send_to_carriers(ReplicaOperation(Kind.EXTEND_SILENCE, (ticks,)))

    def add_annotation(
        self,
        type: AnnotationType,
        author: str,
        visibility: frozenset[str],
        payload: dict[str, Any] | None = None,
    ) -> Annotation:
        annotation = self._transcript.add_annotation(type, author, visibility, payload=payload)
        operation = annotation_operation(annotation)
        for participant_id in self._speculative_ids:
            if participant_id in annotation.visibility:
                self._emit(ApplyToSpeculative(participant_id, operation))
        return annotation

    def end_event(self, cause: EndCause, author: str) -> EventEnd:
        end = self._transcript.end_event(cause, author)
        self._send_to_carriers(end_operation(end))
        return end

    def remove_annotation(self, type: AnnotationType, author: str) -> None:
        removed = self._transcript.remove_annotation(type, author)
        operation = ReplicaOperation(Kind.REMOVE_ANNOTATION, (type, author))
        for participant_id in self._speculative_ids:
            if participant_id in removed.visibility:
                self._emit(ApplyToSpeculative(participant_id, operation))

    def truncate(self, marker: Marker) -> None:
        self._transcript.delete_after(marker)
        operation = ReplicaOperation(Kind.TRUNCATE, (marker,))
        for participant_id in self._speculative_ids:
            self._emit(ApplyToSpeculative(participant_id, operation))

    def _send_new_event(self, event: Event, operation: ReplicaOperation) -> None:
        """Un nouvel événement : l'opération d'ajout aux copies qui le portent,
        un slot `SKIP` aux autres."""
        skip = ReplicaOperation(Kind.SKIP_EVENT)
        for participant_id in self._speculative_ids:
            carried = self._transcript.projects_to(event, participant_id)
            self._emit(ApplyToSpeculative(participant_id, operation if carried else skip))

    def _send_to_carriers(self, operation: ReplicaOperation) -> None:
        """Une extension du dernier événement : aux seules copies qui le
        portent."""
        last = self._transcript.event(len(self._transcript) - 1)
        for participant_id in self._speculative_ids:
            if self._transcript.projects_to(last, participant_id):
                self._emit(ApplyToSpeculative(participant_id, operation))


def annotation_operation(annotation: Annotation) -> ReplicaOperation:
    return ReplicaOperation(
        Kind.ADD_ANNOTATION,
        (
            annotation.type,
            annotation.author,
            annotation.visibility,
            annotation.content,
            annotation.payload,
        ),
    )


def event_payload(event: Event, participant_id: str) -> dict[str, Any]:
    """Le payload d'un événement d'aparté tel que le reçoit un participant :
    l'état des mains porté par un ajout n'est transmis qu'au participant
    ajouté (conception 2.6, 3.2) — un absent l'apprend à la fin de
    l'aparté."""
    if (
        event.type is EventType.ASIDE_ADD_PARTICIPANT
        and event.payload.get("participant") != participant_id
    ):
        return {k: v for k, v in event.payload.items() if k != "hands_raised"}
    return dict(event.payload)


def end_operation(end: EventEnd) -> ReplicaOperation:
    return ReplicaOperation(Kind.END_EVENT, (end.cause, end.author))


def tick_operations(
    transcript: Transcript, event_index: int, tick: int, participant_id: str
) -> list[ReplicaOperation]:
    """Les opérations qui diffusent le tick `tick` de l'événement à la copie
    d'un participant réactif (conception 3.4) : l'ajout de l'événement avec
    son premier tick, ou l'extension d'un tick ; puis les annotations
    visibles qui ferment ce tick ; puis, avec son dernier tick, la fin de
    l'événement si elle est connue (conception 3.2). Un événement invisible
    du participant devient un slot `SKIP`, envoyé avec son premier tick."""
    event = transcript.event(event_index)
    if not transcript.projects_to(event, participant_id):
        return [ReplicaOperation(Kind.SKIP_EVENT)] if tick == 0 else []
    operations = [_tick_content(event, tick, participant_id)]
    for annotation in event.annotations.get(tick, []):
        if participant_id in annotation.visibility:
            operations.append(annotation_operation(annotation))
    if tick == event.duration_ticks - 1 and event.end is not None:
        operations.append(end_operation(event.end))
    return operations


def _tick_content(event: Event, tick: int, participant_id: str) -> ReplicaOperation:
    """L'opération qui porte le contenu d'un tick : l'ajout de l'événement
    avec son premier tick, l'extension d'un tick ensuite."""
    match event.type, tick:
        case EventType.LOCUTION, 0:
            piece = event.text[: event.cuts[0]]
            return ReplicaOperation(
                Kind.ADD_LOCUTION, (event.speaker, piece, (len(piece),), event.visibility)
            )
        case EventType.LOCUTION, _:
            piece = event.text[event.cuts[tick - 1] : event.cuts[tick]]
            return ReplicaOperation(Kind.EXTEND_LOCUTION, (piece, (len(piece),)))
        case EventType.SILENCE, 0:
            return ReplicaOperation(Kind.ADD_SILENCE, (1, event.visibility))
        case EventType.SILENCE, _:
            return ReplicaOperation(Kind.EXTEND_SILENCE, (1,))
        case _:  # un événement d'aparté : un seul tick
            payload = event_payload(event, participant_id)
            return ReplicaOperation(Kind.ADD_EVENT, (event.type, event.visibility, payload))
