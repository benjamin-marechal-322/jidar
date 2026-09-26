from dataclasses import dataclass

from .model import (
    REVEAL_EVENT_AND_PARTICIPANTS,
    REVEAL_EVENT_ONLY,
    Annotation,
    AnnotationType,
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

    locution_gm: str = "[MJ {name} prend la parole]"
    locution_player: str = "[{name}]"
    silence: str = "[Silence {seconds:.1f} s]"
    hand_raise: str = "[{name} lève la main]"
    hand_lower: str = "[{name} baisse la main]"
    aside_request: str = "[{name} demande secrètement un aparté à {target}]"
    aside_request_cancel: str = "[{name} annule sa demande d'aparté]"
    aside_start: str = "[Aparté : {names}]"
    aside_add: str = "[{name} rejoint l'aparté]"
    aside_remove: str = "[{name} quitte l'aparté]"
    aside_end: str = "[Fin d'aparté]"
    reveal_event_only: str = "[Un aparté a eu lieu]"
    reveal_event_and_participants: str = "[Un aparté a eu lieu avec {names}]"
    document_grant: str = "[{document} est remis à {names}]"
    document_revoke: str = "[{document} est retiré à {names}]"


def display_name(transcript: Transcript, participant_id: str) -> str:
    participant = transcript.participant(participant_id)
    if participant.role is ParticipantRole.GAME_MASTER:
        return f"MJ {participant.name}"
    return participant.name


def _names(transcript: Transcript, participant_ids: list[str]) -> str:
    return ", ".join(display_name(transcript, pid) for pid in participant_ids)


def _document_title(transcript: Transcript, payload: dict) -> str:
    document_id = payload.get("document_id", "")
    document = transcript.document(document_id)
    return document.metadata.get("title", document_id)


def _annotation_text(
    annotation: Annotation, transcript: Transcript, fmt: TextFormat
) -> str:
    name = display_name(transcript, annotation.author)
    if annotation.type is AnnotationType.HAND_RAISE:
        return fmt.hand_raise.format(name=name)
    if annotation.type is AnnotationType.HAND_LOWER:
        return fmt.hand_lower.format(name=name)
    if annotation.type is AnnotationType.ASIDE_REQUEST:
        return fmt.aside_request.format(
            name=name, target=display_name(transcript, transcript.game_master().id)
        )
    if annotation.type is AnnotationType.ASIDE_REQUEST_CANCEL:
        return fmt.aside_request_cancel.format(name=name)
    raise ValueError(f"annotation inconnue : {annotation.type}")


def _splice(
    text: str, annotations: list[Annotation], transcript: Transcript, fmt: TextFormat
) -> str:
    pieces: list[str] = []
    prev = 0
    for annotation in annotations:
        if annotation.position > len(text):
            break
        if annotation.position < prev:
            continue
        pieces.append(text[prev : annotation.position].rstrip())
        pieces.append(_annotation_text(annotation, transcript, fmt))
        prev = annotation.position
    pieces.append(text[prev:].lstrip())
    return " ".join(p for p in pieces if p)


def _render_projected(
    view: ParticipantView, index: int, transcript: Transcript, fmt: TextFormat
) -> str:
    projected = view.events[index]
    event = projected.event
    if event.type is EventType.LOCUTION:
        speaker = transcript.participant(event.speaker)
        if speaker.role is ParticipantRole.GAME_MASTER:
            head = fmt.locution_gm.format(name=speaker.name)
        else:
            head = fmt.locution_player.format(name=speaker.name)
        text = view.locution_text_up_to(index)
        body = _splice(text, projected.visible_annotations, transcript, fmt)
        return f"{head} {body}".strip()
    if event.type is EventType.SILENCE:
        seconds = view.silence_elapsed_ticks(index) * SILENCE_TICK_DURATION
        return fmt.silence.format(seconds=seconds)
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
        if projected.reveal_level == REVEAL_EVENT_ONLY:
            return fmt.reveal_event_only
        if projected.reveal_level == REVEAL_EVENT_AND_PARTICIPANTS:
            return fmt.reveal_event_and_participants.format(
                names=_names(transcript, event.payload.get("reveal_participants", []))
            )
        return fmt.aside_end
    if event.type is EventType.DOCUMENT_GRANT:
        return fmt.document_grant.format(
            document=_document_title(transcript, event.payload),
            names=_names(transcript, event.payload.get("participants", [])),
        )
    if event.type is EventType.DOCUMENT_REVOKE:
        return fmt.document_revoke.format(
            document=_document_title(transcript, event.payload),
            names=_names(transcript, event.payload.get("participants", [])),
        )
    raise ValueError(f"événement non rendu : {event.type}")


def render_view(view: ParticipantView, fmt: TextFormat = TextFormat()) -> str:
    """Rendu texte de la vue d'un participant (couche de présentation par défaut)."""
    transcript = view.transcript
    return " ".join(
        _render_projected(view, index, transcript, fmt) for index, _ in enumerate(view.events)
    )
