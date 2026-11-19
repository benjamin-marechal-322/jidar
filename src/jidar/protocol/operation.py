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
    REMOVE_END = "remove_end"
    ADD_DOCUMENT = "add_document"
    SKIP_EVENT = "skip_event"
    TRUNCATE = "truncate"


@dataclass(frozen=True)
class ReplicaOperation:
    """Une opération à appliquer à la copie d'un participant (conception 3.2).

    `data` porte les arguments exacts de l'opération du cœur :

    - ADD_EVENT : `(type, visibility, payload)` — événement d'aparté ;
    - ADD_LOCUTION : `(speaker, visibility)` — la locution, réduite à son
      tick d'ouverture ; son texte vient par EXTEND_LOCUTION ;
    - ADD_SILENCE : `(ticks, visibility)` — le silence, son tick
      d'ouverture et `ticks ≥ 0` ticks de silence ;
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
    - REMOVE_END : `()` — retrait de la fin du dernier événement, qu'une
      coupure à sa frontière de fin remplace (conception 4.4) ; voie
      spéculative seulement ;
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
    Kind = ReplicaOperationKind
    match operation.kind, operation.data:
        case Kind.TRUNCATE, (marker,):
            core.delete_after(marker)
        case Kind.ADD_EVENT, (event_type, visibility, payload):
            core.add_event(event_type, visibility=visibility, payload=payload)
        case Kind.ADD_LOCUTION, (speaker, visibility):
            core.add_locution(speaker, visibility=visibility)
        case Kind.ADD_SILENCE, (ticks, visibility):
            core.add_silence(ticks, visibility=visibility)
        case Kind.EXTEND_LOCUTION, (text, cuts):
            core.extend_locution(text, cuts)
        case Kind.EXTEND_SILENCE, (ticks,):
            core.extend_silence(ticks)
        case Kind.ADD_ANNOTATION, (annotation_type, author, visibility, content, payload):
            core.add_annotation(
                annotation_type, author, visibility, content=content, payload=payload
            )
        case Kind.REMOVE_ANNOTATION, (annotation_type, author):
            core.remove_annotation(annotation_type, author)
        case Kind.END_EVENT, (cause, author):
            core.end_event(cause, author)
        case Kind.REMOVE_END, ():
            core.remove_end()
        case Kind.ADD_DOCUMENT, (document,):
            core.add_document(document)
        case Kind.SKIP_EVENT, ():
            core.skip_event()
        case kind, data:
            raise ValueError(f"opération de réplique mal formée : {kind}, {data!r}")
