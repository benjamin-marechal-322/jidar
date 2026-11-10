"""Opérations de copie (conception 3.2) : le moteur transmet des opérations,
pas des objets — chaque participant les applique à sa propre copie du
transcript.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Any

from jidar.transcript.model import TranscriptCore


class ReplicaOperationKind(Enum):
    """Opérations du cœur applicables à une copie : ajout en queue,
    prolongement du dernier événement, slot d'un événement non porté,
    retrait d'une annotation et troncature — ces deux dernières sur la voie
    spéculative seulement (la voie réactive est append-only).
    """

    ADD_EVENT = "add_event"
    ADD_LOCUTION = "add_locution"
    ADD_SILENCE = "add_silence"
    EXTEND_LOCUTION = "extend_locution"
    EXTEND_SILENCE = "extend_silence"
    ADD_ANNOTATION = "add_annotation"
    REMOVE_ANNOTATION = "remove_annotation"
    END_EVENT = "end_event"
    ADD_DOCUMENT = "add_document"
    SKIP_EVENT = "skip_event"
    TRUNCATE = "truncate"


@dataclass(frozen=True)
class ReplicaOperation:
    """Une opération à appliquer à la copie d'un participant (conception 3.2).

    `data` porte les arguments exacts de l'opération du cœur :

    - ADD_EVENT : `(type, visibility, payload)` — événement d'aparté ;
    - ADD_LOCUTION : `(speaker, text, cuts, visibility)` — contenu
      canonique ;
    - ADD_SILENCE : `(ticks, visibility)` ;
    - EXTEND_LOCUTION : `(text, cuts)` — partie canonique : un morceau entier
      (voie spéculative) ou un seul tick, même au milieu d'un mot (voie
      réactive) ;
    - EXTEND_SILENCE : `(ticks,)` ;
    - ADD_ANNOTATION : `(type, author, visibility, content, payload)` ;
    - REMOVE_ANNOTATION : `(type, author)` — retrait de la dernière
      frontière, voie spéculative seulement (un geste annulé avant d'être
      entendu, spec II.1) ;
    - END_EVENT : `(cause, author)` — la fin du dernier événement (spec
      I.2) ;
    - ADD_DOCUMENT : `(document,)` ;
    - SKIP_EVENT : `()` — slot d'un événement non porté ;
    - TRUNCATE : `(marker,)` — le marqueur du transcript, appliqué tel quel.
    """

    kind: ReplicaOperationKind
    data: tuple[Any, ...] = ()


def apply_to_core(core: TranscriptCore, operation: ReplicaOperation) -> None:
    """Applique une opération au cœur d'une copie, à l'identique sur les deux
    voies : la copie rejoue l'opération sur le contenu canonique, sans rien
    recalculer.
    """
    kind = operation.kind
    data = operation.data
    if kind is ReplicaOperationKind.TRUNCATE:
        if len(data) != 1:
            raise ValueError("l'opération TRUNCATE porte le marqueur (III.2)")
        core.delete_after(data[0])
    elif kind is ReplicaOperationKind.ADD_EVENT:
        event_type, visibility, payload = data
        core.add_event(event_type, visibility=visibility, payload=payload)
    elif kind is ReplicaOperationKind.ADD_LOCUTION:
        speaker, text, cuts, visibility = data
        core.add_locution(speaker, text, cuts, visibility=visibility)
    elif kind is ReplicaOperationKind.ADD_SILENCE:
        ticks, visibility = data
        core.add_silence(ticks, visibility=visibility)
    elif kind is ReplicaOperationKind.EXTEND_LOCUTION:
        text, cuts = data
        core.extend_locution(text, cuts)
    elif kind is ReplicaOperationKind.EXTEND_SILENCE:
        (ticks,) = data
        core.extend_silence(ticks)
    elif kind is ReplicaOperationKind.ADD_ANNOTATION:
        annotation_type, author, visibility, content, payload = data
        core.add_annotation(
            annotation_type, author, visibility, content=content, payload=payload
        )
    elif kind is ReplicaOperationKind.REMOVE_ANNOTATION:
        annotation_type, author = data
        core.remove_annotation(annotation_type, author)
    elif kind is ReplicaOperationKind.END_EVENT:
        cause, author = data
        core.end_event(cause, author)
    elif kind is ReplicaOperationKind.ADD_DOCUMENT:
        (document,) = data
        core.add_document(document)
    elif kind is ReplicaOperationKind.SKIP_EVENT:
        core.skip_event()
    else:
        raise ValueError(f"opération de réplique inconnue : {kind}")
