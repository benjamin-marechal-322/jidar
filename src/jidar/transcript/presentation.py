from dataclasses import dataclass

from .model import (
    REVEAL_EVENT_AND_PARTICIPANTS,
    REVEAL_EVENT_ONLY,
    REVEAL_NONE,
    Annotation,
    AnnotationType,
    Event,
    EventType,
    ParticipantRole,
    Transcript,
    TranscriptCore,
)
from .pacing import SILENCE_TICK_DURATION


@dataclass(frozen=True)
class TextFormat:
    """Marqueurs du format texte par défaut (spécifiée dans doc/spec/Amendements.md).

    La présentation est une couche interchangeable : un autre consommateur
    fournira son propre TextFormat. Le contexte d'un participant LLM est ce
    même rendu de la réplique (A.24).
    """

    locution: str = "[{name} parle]"
    silence: str = "[Silence {seconds:.1f} s]"
    hand_raise: str = "[{name} lève la main]"
    hand_lower: str = "[{name} baisse la main]"
    aside_request: str = "[{name} demande un aparté]"
    aside_request_cancel: str = "[{name} annule sa demande d'aparté]"
    aside_start: str = "[Aparté : {names}]"
    aside_add: str = "[{name} rejoint l'aparté]"
    aside_remove: str = "[{name} quitte l'aparté]"
    aside_end: str = "[Fin d'aparté]"
    reveal_event_only: str = "[Un aparté a eu lieu]"
    reveal_event_and_participants: str = "[Un aparté a eu lieu avec : {names}]"
    document_grant: str = "[Le document \"{document}\" est remis à : {names}]"
    document_revoke: str = "[Le document \"{document}\" est retiré à : {names}]"


def display_name(source: Transcript | TranscriptCore, participant_id: str) -> str:
    participant = source.participant(participant_id)
    if participant.role is ParticipantRole.GAME_MASTER:
        return f"MJ {participant.name}"
    return participant.name


def _names(source: Transcript | TranscriptCore, participant_ids: list[str]) -> str:
    return ", ".join(display_name(source, pid) for pid in participant_ids)


def _document_title(source: Transcript | TranscriptCore, payload: dict) -> str:
    """Titre affiché du document référencé par `document_id` dans le payload
    de l'annotation (metadata["title"], sinon l'identifiant)."""
    document_id = payload.get("document_id", "")
    document = source.document(document_id)
    return document.metadata.get("title", document_id)


def _annotation_text(
    annotation: Annotation, source: Transcript | TranscriptCore, fmt: TextFormat
) -> str:
    name = display_name(source, annotation.author)
    if annotation.type is AnnotationType.HAND_RAISE:
        return fmt.hand_raise.format(name=name)
    if annotation.type is AnnotationType.HAND_LOWER:
        return fmt.hand_lower.format(name=name)
    if annotation.type is AnnotationType.ASIDE_REQUEST:
        return fmt.aside_request.format(name=name)
    if annotation.type is AnnotationType.ASIDE_REQUEST_CANCEL:
        return fmt.aside_request_cancel.format(name=name)
    if annotation.type is AnnotationType.DOCUMENT_GRANT:
        return fmt.document_grant.format(
            document=_document_title(source, annotation.payload),
            names=_names(source, annotation.payload.get("participants", [])),
        )
    if annotation.type is AnnotationType.DOCUMENT_REVOKE:
        return fmt.document_revoke.format(
            document=_document_title(source, annotation.payload),
            names=_names(source, annotation.payload.get("participants", [])),
        )
    raise ValueError(f"annotation inconnue : {annotation.type}")


def _splice(
    source: Transcript | TranscriptCore,
    event: Event,
    text: str,
    participant_id: str,
    fmt: TextFormat,
) -> str:
    """Splice les annotations visibles du participant dans le texte entier
    d'une locution (I.2, A.4, A.17) : l'annotation est splicée à la borne
    droite de son tick (A.20), les annotations visibles d'un même tick
    ordonnées par auteur (A.17)."""
    pieces: list[str] = []
    prev = 0
    for position, annotations in event.annotations.items():
        anchor = event.cuts[position]
        visible = sorted(
            (a for a in annotations if participant_id in a.visibility),
            key=lambda a: a.author,
        )
        if not visible:
            continue
        pieces.append(text[prev:anchor].rstrip())
        for annotation in visible:
            pieces.append(_annotation_text(annotation, source, fmt))
        prev = anchor
    pieces.append(text[prev:].lstrip())
    return " ".join(p for p in pieces if p)


def _render_event(
    source: Transcript | TranscriptCore,
    event: Event,
    participant_id: str,
    fmt: TextFormat,
) -> str | None:
    """Rendu complet d'un événement porté par la réplique (A.5, A.24) : la
    réplique est totalement rendable — plus de coupe au présent de la vue
    (A.21 rétracté)."""
    if participant_id not in event.visibility:
        # Seul le cas de révélation est porté (I.8, A.24) : un `aside_end`
        # invisible à révélation non nulle rend son marqueur, inséré à la
        # place de l'aparté tout entier.
        if event.type is not EventType.ASIDE_END:
            raise ValueError("événement invisible porté sans révélation")
        level = event.payload.get("reveal_level", REVEAL_NONE)
        if level == REVEAL_EVENT_ONLY:
            return fmt.reveal_event_only
        if level == REVEAL_EVENT_AND_PARTICIPANTS:
            return fmt.reveal_event_and_participants.format(
                names=_names(source, event.payload.get("reveal_participants", []))
            )
        return None
    if event.type is EventType.LOCUTION:
        head = fmt.locution.format(name=display_name(source, event.speaker))
        body = _splice(source, event, event.text, participant_id, fmt)
        return f"{head} {body}".strip()
    if event.type is EventType.SILENCE:
        pieces = [fmt.silence.format(seconds=event.duration_ticks * SILENCE_TICK_DURATION)]
        for annotations in event.annotations.values():
            for annotation in annotations:
                if participant_id in annotation.visibility:
                    pieces.append(_annotation_text(annotation, source, fmt))
        return " ".join(pieces)
    if event.type is EventType.ASIDE_START:
        names = _names(source, event.payload.get("participants", []))
        return fmt.aside_start.format(names=names)
    if event.type is EventType.ASIDE_ADD_PARTICIPANT:
        name = display_name(source, event.payload.get("participant", ""))
        return fmt.aside_add.format(name=name)
    if event.type is EventType.ASIDE_REMOVE_PARTICIPANT:
        name = display_name(source, event.payload.get("participant", ""))
        return fmt.aside_remove.format(name=name)
    if event.type is EventType.ASIDE_END:
        return fmt.aside_end
    raise ValueError(f"événement non rendu : {event.type}")


def render_view(
    replica: TranscriptCore, participant_id: str, fmt: TextFormat = TextFormat()
) -> str:
    """Rendu texte de la réplique d'un participant (couche de présentation
    par défaut, A.5). La réplique est totalement rendable (A.24) : chaque
    événement porté se rend entier, les slots SKIP (événements non portés)
    ne rendent rien, et la position de chaque slot est l'index du
    transcript. Le filtrage par visibilité est fait par le moteur avant
    l'attachement à la réplique ; ici la présentation ne lit que la
    réplique, pour le participant donné."""
    pieces = []
    for event in replica.events:
        if event.type is EventType.SKIP:
            continue
        piece = _render_event(replica, event, participant_id, fmt)
        if piece:
            pieces.append(piece)
    return " ".join(pieces)
