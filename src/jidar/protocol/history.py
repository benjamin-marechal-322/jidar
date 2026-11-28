"""L'histoire d'une partie en opérations de copie (conception 3.2, 4.7) :
les opérations qui reconstruisent un transcript — en entier, ou tel que le
voit un participant —, leur écriture en JSON et la reconstruction. Elles
servent à sauvegarder une partie et à la reprendre : le moteur qui reprend
envoie à chacun l'histoire qu'il voit, et la partie continue."""

from collections.abc import Iterable, Sequence
from enum import Enum
from typing import Any

from jidar.transcript import (
    AnnotationType,
    Document,
    EndCause,
    Event,
    EventType,
    Marker,
    Participant,
    ParticipantRole,
    Transcript,
    TranscriptCore,
)

from .operation import ReplicaOperation, ReplicaOperationKind, apply_to_core

Kind = ReplicaOperationKind

#: Les énumérations que porte une opération, par nom (écriture JSON).
_ENUMS: dict[str, type[Enum]] = {
    cls.__name__: cls
    for cls in (AnnotationType, EndCause, EventType, ParticipantRole, ReplicaOperationKind)
}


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


def history_operations(
    source: Transcript | TranscriptCore, viewer: str | None = None
) -> list[ReplicaOperation]:
    """Les opérations qui reconstruisent le transcript dans un cœur vide :
    en entier (`viewer` absent : tous les événements et annotations, les
    documents), ou la copie du participant `viewer` — un slot `SKIP` pour
    un événement qu'il ne voit pas, ses seules annotations visibles, le
    payload qu'il reçoit, sans les documents, que le protocole ne pilote pas
    encore (conception 6). Les ticks d'un événement vont par morceaux, d'une
    annotation à la suivante : chaque annotation ferme son tick."""
    operations: list[ReplicaOperation] = []
    if viewer is None:
        operations += [ReplicaOperation(Kind.ADD_DOCUMENT, (document,))
                       for document in source.documents.values()]
    for event in source.events:
        if viewer is not None and viewer not in event.visibility:
            operations.append(ReplicaOperation(Kind.SKIP_EVENT))
            continue
        operations += _event_operations(event, viewer)
        if event.end is not None:
            operations.append(ReplicaOperation(Kind.END_EVENT, (event.end.cause, event.end.author)))
    return operations


def _event_operations(event: Event, viewer: str | None) -> list[ReplicaOperation]:
    match event.type:
        case EventType.LOCUTION:
            operations = [ReplicaOperation(Kind.ADD_LOCUTION, (event.speaker, event.visibility))]
        case EventType.SILENCE:
            operations = [ReplicaOperation(Kind.ADD_SILENCE, (0, event.visibility))]
        case _:  # un événement d'aparté : un seul tick
            payload = dict(event.payload) if viewer is None else event_payload(event, viewer)
            return [ReplicaOperation(Kind.ADD_EVENT, (event.type, event.visibility, payload))]
    # les ticks de contenu, par morceaux qui finissent à un tick annoté ou au bout
    stops = sorted(p for p, annotations in event.annotations.items()
                   if p > 0 and _seen(annotations, viewer))
    stops = [p for p in stops if p < event.duration_ticks - 1] + [event.duration_ticks - 1]
    operations += _annotations(event, 0, viewer)
    first = 1
    for last in stops:
        if last < first:
            continue
        operations.append(_extension(event, first, last))
        operations += _annotations(event, last, viewer)
        first = last + 1
    return operations


def _seen(annotations, viewer: str | None) -> bool:
    return any(viewer is None or viewer in a.visibility for a in annotations)


def _annotations(event: Event, position: int, viewer: str | None) -> list[ReplicaOperation]:
    return [
        ReplicaOperation(Kind.ADD_ANNOTATION,
                         (a.type, a.author, a.visibility, a.content, dict(a.payload)))
        for a in event.annotations.get(position, [])
        if viewer is None or viewer in a.visibility
    ]


def _extension(event: Event, first: int, last: int) -> ReplicaOperation:
    """Les ticks de contenu `first` à `last` d'une locution ou d'un silence."""
    if event.type is EventType.SILENCE:
        return ReplicaOperation(Kind.EXTEND_SILENCE, (last - first + 1,))
    base = event.cuts[first - 1]
    text = event.text[base : event.cuts[last]]
    return ReplicaOperation(Kind.EXTEND_LOCUTION,
                            (text, tuple(c - base for c in event.cuts[first : last + 1])))


def rebuild(participants: Sequence[Participant], operations: Iterable[ReplicaOperation]
            ) -> TranscriptCore:
    """Le cœur que reconstruisent les opérations."""
    core = TranscriptCore(list(participants))
    for operation in operations:
        apply_to_core(core, operation)
    return core


# --- JSON ---------------------------------------------------------------------


def encode_operations(operations: Iterable[ReplicaOperation]) -> list:
    """Les opérations en valeurs JSON : `[espèce, données…]`."""
    return [[op.kind.value, *(_encode(value) for value in op.data)] for op in operations]


def decode_operations(data: Iterable[list]) -> list[ReplicaOperation]:
    """Les opérations écrites par `encode_operations` ; `ValueError` sur une
    écriture mal formée."""
    try:
        return [ReplicaOperation(Kind(item[0]), tuple(_decode(v) for v in item[1:]))
                for item in data]
    except (KeyError, TypeError, IndexError) as error:
        raise ValueError(f"opérations mal écrites : {error!r}") from error


def encode_participants(participants: Iterable[Participant]) -> list:
    return [[p.id, p.name, p.role.value] for p in participants]


def decode_participants(data: Iterable[list]) -> list[Participant]:
    return [Participant(pid, name, ParticipantRole(role)) for pid, name, role in data]


def _encode(value: Any) -> Any:
    """Une valeur en JSON ; les types que JSON n'a pas sont étiquetés."""
    match value:
        case None | bool() | int() | float() | str():
            return value
        case Enum():
            return {"$e": type(value).__name__, "v": value.value}
        case frozenset() | set():
            return {"$s": sorted((_encode(v) for v in value), key=repr)}
        case tuple():
            return {"$t": [_encode(v) for v in value]}
        case list():
            return [_encode(v) for v in value]
        case dict():
            if not all(isinstance(k, str) for k in value):
                raise ValueError(f"clé non textuelle : {value!r}")
            return {"$d": {k: _encode(v) for k, v in value.items()}}
        case Document():
            return {"$doc": [value.id, value.content, _encode(value.metadata)]}
        case Marker():
            return {"$m": [value.event_index, value.boundary]}
    raise ValueError(f"valeur non écrivable : {value!r}")


def _decode(value: Any) -> Any:
    match value:
        case list():
            return [_decode(v) for v in value]
        case {"$e": name, "v": v}:
            return _ENUMS[name](v)
        case {"$s": items}:
            return frozenset(_decode(v) for v in items)
        case {"$t": items}:
            return tuple(_decode(v) for v in items)
        case {"$d": items}:
            return {k: _decode(v) for k, v in items.items()}
        case {"$doc": [document_id, content, metadata]}:
            return Document(document_id, content, _decode(metadata))
        case {"$m": [event_index, boundary]}:
            return Marker(event_index, boundary)
        case dict():
            raise ValueError(f"valeur mal écrite : {value!r}")
    return value
