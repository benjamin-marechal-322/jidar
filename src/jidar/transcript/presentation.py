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
)
from .pacing import SILENCE_TICK_DURATION
from .view import ParticipantView


@dataclass(frozen=True)
class TextFormat:
    """Marqueurs du format texte par défaut (specifiée dans doc/spec/Amendements.md).

    La présentation est une couche interchangeable : un autre consommateur
    (ex. construction de prompt LLM) fournira son propre TextFormat.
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


def display_name(transcript: Transcript, participant_id: str) -> str:
    participant = transcript.participant(participant_id)
    if participant.role is ParticipantRole.GAME_MASTER:
        return f"MJ {participant.name}"
    return participant.name


def _names(transcript: Transcript, participant_ids: list[str]) -> str:
    return ", ".join(display_name(transcript, pid) for pid in participant_ids)


def _document_title(transcript: Transcript, payload: dict) -> str:
    """Titre affiché du document référencé par `document_id` dans le payload
    de l'annotation (metadata["title"], sinon l'identifiant)."""
    document_id = payload.get("document_id", "")
    document = transcript.document(document_id)
    return document.metadata.get("title", document_id)


def _annotation_text(annotation: Annotation, transcript: Transcript, fmt: TextFormat) -> str:
    name = display_name(transcript, annotation.author)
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
            document=_document_title(transcript, annotation.payload),
            names=_names(transcript, annotation.payload.get("participants", [])),
        )
    if annotation.type is AnnotationType.DOCUMENT_REVOKE:
        return fmt.document_revoke.format(
            document=_document_title(transcript, annotation.payload),
            names=_names(transcript, annotation.payload.get("participants", [])),
        )
    raise ValueError(f"annotation inconnue : {annotation.type}")


def _splice(
    view: ParticipantView,
    event: Event,
    text: str,
    ticks_count: int,
    transcript: Transcript,
    fmt: TextFormat,
) -> str:
    pieces: list[str] = []
    prev = 0
    for position, annotations in event.annotations.items():
        if position >= ticks_count:
            break
        # l'annotation est splicée à la borne droite de son tick (A.20)
        anchor = event.cuts[position]
        visible = sorted(
            (a for a in annotations if view.is_visible(a.visibility)),
            key=lambda a: a.author,
        )
        if not visible:
            continue
        pieces.append(text[prev:anchor].rstrip())
        for annotation in visible:
            pieces.append(_annotation_text(annotation, transcript, fmt))
        prev = anchor
    pieces.append(text[prev:].lstrip())
    return " ".join(p for p in pieces if p)


def _diffused_ticks(view: ParticipantView, index: int, event: Event) -> int:
    """Ticks diffusés d'un événement de la vue : le présent (marqueur) si
    l'événement le porte, la durée entière sinon (A.21)."""
    marker = view.marker()
    return marker.tick if index == marker.event_index else event.duration_ticks


def _render_projected(
    view: ParticipantView, index: int, event: Event, transcript: Transcript, fmt: TextFormat
) -> str | None:
    if not view.is_visible(event.visibility):
        # Seul le cas de révélation est stocké (A.21) : un `aside_end`
        # invisible à révélation non nulle rend son marqueur (I.8), inséré
        # à la place de l'aparté tout entier.
        if event.type is not EventType.ASIDE_END:
            raise ValueError("événement invisible stocké sans révélation")
        level = event.payload.get("reveal_level", REVEAL_NONE)
        if level == REVEAL_EVENT_ONLY:
            return fmt.reveal_event_only
        if level == REVEAL_EVENT_AND_PARTICIPANTS:
            return fmt.reveal_event_and_participants.format(
                names=_names(transcript, event.payload.get("reveal_participants", []))
            )
        return None
    if event.type is EventType.LOCUTION:
        ticks_count = _diffused_ticks(view, index, event)
        if ticks_count == 0:
            return None  # fail-closed : rien n'a été diffusé (A.17, A.21)
        head = fmt.locution.format(name=display_name(transcript, event.speaker))
        text = view.locution_text_up_to(index)
        body = _splice(view, event, text, ticks_count, transcript, fmt)
        return f"{head} {body}".strip()
    if event.type is EventType.SILENCE:
        elapsed = _diffused_ticks(view, index, event)
        if elapsed == 0:
            return None  # fail-closed : rien n'a été diffusé (A.17, A.21)
        pieces = [fmt.silence.format(seconds=elapsed * SILENCE_TICK_DURATION)]
        for position, annotations in event.annotations.items():
            if position >= elapsed:
                break
            for annotation in annotations:
                if view.is_visible(annotation.visibility):
                    pieces.append(_annotation_text(annotation, transcript, fmt))
        return " ".join(pieces)
    # Les événements instantanés se rendent dès leur projection : leur tick
    # unique est diffusé à la projection (A.21).
    if event.type is EventType.ASIDE_START:
        names = _names(transcript, event.payload.get("participants", []))
        return fmt.aside_start.format(names=names)
    if event.type is EventType.ASIDE_ADD_PARTICIPANT:
        name = display_name(transcript, event.payload.get("participant", ""))
        return fmt.aside_add.format(name=name)
    if event.type is EventType.ASIDE_REMOVE_PARTICIPANT:
        name = display_name(transcript, event.payload.get("participant", ""))
        return fmt.aside_remove.format(name=name)
    if event.type is EventType.ASIDE_END:
        return fmt.aside_end
    raise ValueError(f"événement non rendu : {event.type}")


def render_view(view: ParticipantView, fmt: TextFormat = TextFormat()) -> str:
    """Rendu texte de la vue d'un participant (couche de présentation par
    défaut). Les slots vides (événements invisibles) ne rendent rien, et la
    position de chaque slot est l'index du transcript (A.21)."""
    transcript = view.transcript
    pieces = []
    for index, event in enumerate(view.events):
        if event is None:
            continue
        piece = _render_projected(view, index, event, transcript, fmt)
        if piece:
            pieces.append(piece)
    return " ".join(pieces)
