"""Opérations de réplique (A.24) : le moteur transmet les opérations, pas
les objets — la réplique est une copie locale du cœur du transcript, ses
événements sont des objets indépendants de ceux du transcript moteur."""

from dataclasses import dataclass
from enum import Enum
from typing import Any

from jidar.transcript.model import TranscriptCore


class ReplicaOperationKind(Enum):
    """Opérations appliquées au cœur de la réplique (A.24) : l'append à la
    queue (`add_event`, `add_locution`, `add_silence`, `add_annotation`,
    `add_document`), l'extension du dernier événement (`extend_locution`,
    `extend_silence`), la réservation d'un slot SKIP (`skip_event`) et la
    troncature (`delete_after`) — la dernière n'est portée que par la voie
    LLM (la voie humaine est append-only, jamais de troncature, A.23)."""

    ADD_EVENT = "add_event"
    ADD_LOCUTION = "add_locution"
    ADD_SILENCE = "add_silence"
    EXTEND_LOCUTION = "extend_locution"
    EXTEND_SILENCE = "extend_silence"
    ADD_ANNOTATION = "add_annotation"
    ADD_DOCUMENT = "add_document"
    SKIP_EVENT = "skip_event"
    TRUNCATE = "truncate"


@dataclass(frozen=True)
class ReplicaOperation:
    """Opération à appliquer sur la réplique d'un participant (A.23, A.24).

    `data` porte les arguments exacts de l'opération correspondante du
    cœur de la réplique, selon l'espèce :

    - ADD_EVENT : `(type, visibility, payload)` — événement instantané
      (apartés, I.8) ;
    - ADD_LOCUTION : `(speaker, text, cuts, visibility)` — le texte
      normalisé et les bornes des ticks fermés (A.17, A.20) ;
    - ADD_SILENCE : `(ticks, visibility)` ;
    - EXTEND_LOCUTION : `(text, cuts)` — la partie normalisée et ses
      bornes de coupures (A.20) : un chunk entier (voie spéculative) ou un
      seul tick, intra-mot compris (diffusion tick par tick de la voie
      réactive) ;
    - EXTEND_SILENCE : `(ticks,)` — incrément strictement positif ;
    - ADD_ANNOTATION : `(type, author, visibility, content, payload)` ;
    - ADD_DOCUMENT : `(document,)` — le document déclaré (I.9) ;
    - SKIP_EVENT : `()` — slot SKIP (événement non porté, A.24) ;
    - TRUNCATE : `(marqueur,)` — le marqueur (espace du transcript,
      III.2) s'applique tel quel à la réplique (A.24).
    """

    kind: ReplicaOperationKind
    data: tuple[Any, ...] = ()


def apply_to_core(core: TranscriptCore, operation: ReplicaOperation) -> None:
    """Applique une opération de réplique à un cœur de transcript (A.24) :
    le mécanisme commun aux répliques humaine et LLM.

    L'opération porte le contenu canonique — texte normalisé et bornes de
    coupures (A.17, A.20) : la réplique re-exécute l'opération sur son
    cœur, sans recalcul — la normalisation et le découpage en ticks sont
    la couche qui reçoit le texte brut (le moteur), la réplique reproduit
    le contenu du transcript moteur par construction."""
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
    elif kind is ReplicaOperationKind.ADD_DOCUMENT:
        (document,) = data
        core.add_document(document)
    elif kind is ReplicaOperationKind.SKIP_EVENT:
        core.skip_event()
    else:
        raise ValueError(f"opération de réplique inconnue : {kind}")
