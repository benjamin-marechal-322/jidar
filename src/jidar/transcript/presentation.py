"""Présentation : rendu texte de la copie d'un participant (conception 2.9)."""

from dataclasses import dataclass, replace

from .model import (
    Annotation,
    AnnotationType,
    EndCause,
    Event,
    EventType,
    ParticipantRole,
    Transcript,
    TranscriptCore,
)
from .pacing import SILENCE_TICK_DURATION


@dataclass(frozen=True)
class TextFormat:
    """Gabarits du format texte par défaut (conception 2.9). La présentation est
    interchangeable : un autre consommateur fournit son propre format.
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
    document_grant: str = "[Le document \"{document}\" est remis à : {names}]"
    document_revoke: str = "[Le document \"{document}\" est retiré à : {names}]"
    cut_by_take_floor: str = "[{name} coupe la parole]"
    cut_by_start_silence: str = "[{name} s'interrompt]"
    cut_by_aside_start: str = "[{name} commence un aparté]"
    cut_by_aside_change: str = "[{name} modifie l'aparté]"
    cut_by_aside_end: str = "[{name} termine l'aparté]"
    event_separator: str = "\n"


def display_name(source: Transcript | TranscriptCore, participant_id: str) -> str:
    participant = source.participant(participant_id)
    if participant.role is ParticipantRole.GAME_MASTER:
        return f"MJ {participant.name}"
    return participant.name


def _names(source: Transcript | TranscriptCore, participant_ids: list[str]) -> str:
    return ", ".join(display_name(source, pid) for pid in participant_ids)


def _document_title(source: Transcript | TranscriptCore, payload: dict) -> str:
    """Titre affiché du document de l'annotation : `metadata["title"]`, à défaut l'identifiant."""
    document_id = payload.get("document_id", "")
    document = source.document(document_id)
    return document.metadata.get("title", document_id)


def _annotation_text(
    annotation: Annotation, source: Transcript | TranscriptCore, fmt: TextFormat
) -> str:
    name = display_name(source, annotation.author)
    match annotation.type:
        case AnnotationType.HAND_RAISE:
            return fmt.hand_raise.format(name=name)
        case AnnotationType.HAND_LOWER:
            return fmt.hand_lower.format(name=name)
        case AnnotationType.ASIDE_REQUEST:
            return fmt.aside_request.format(name=name)
        case AnnotationType.ASIDE_REQUEST_CANCEL:
            return fmt.aside_request_cancel.format(name=name)
        case AnnotationType.DOCUMENT_GRANT | AnnotationType.DOCUMENT_REVOKE:
            template = (
                fmt.document_grant
                if annotation.type is AnnotationType.DOCUMENT_GRANT
                else fmt.document_revoke
            )
            return template.format(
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
    """Insère dans le texte d'une locution les annotations visibles du
    participant, à la frontière qu'elles ferment (la borne de leur tick),
    celles d'une même frontière par ordre d'auteur.
    """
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


def _render_silence(
    source: Transcript | TranscriptCore,
    event: Event,
    participant_id: str,
    fmt: TextFormat,
) -> str:
    """Rendu d'un silence (spec I.5) : une annotation visible coupe le
    silence à sa frontière — le silence écoulé, la balise, puis le silence
    qui reprend (`[Silence 2.3 s] [Benjamin lève la main] [Silence 1.0 s]`).
    Une annotation invisible du participant ne coupe rien ; une annotation
    à la fin du silence n'est suivie d'aucun silence."""
    pieces: list[str] = []
    start = 0
    for position, annotations in event.annotations.items():
        visible = sorted(
            (a for a in annotations if participant_id in a.visibility),
            key=lambda a: a.author,
        )
        if not visible:
            continue
        boundary = position + 1
        pieces.append(fmt.silence.format(seconds=(boundary - start) * SILENCE_TICK_DURATION))
        pieces.extend(_annotation_text(annotation, source, fmt) for annotation in visible)
        start = boundary
    if start < event.duration_ticks or not pieces:
        remaining = event.duration_ticks - start
        pieces.append(fmt.silence.format(seconds=remaining * SILENCE_TICK_DURATION))
    return " ".join(pieces)


def _missed_hands(
    source: Transcript | TranscriptCore,
    event: Event,
    fmt: TextFormat,
    marker: str,
) -> str:
    """Les changements de main que la copie a manqués pendant l'aparté
    (spec I.8), rendus juste avant le marqueur de l'événement : l'écart
    entre l'état des mains perçu avant l'événement et celui du monde porté
    par l'événement. Aucun écart pour qui a suivi l'aparté."""
    if "hands_raised" not in event.payload:
        return marker
    world = frozenset(event.payload["hands_raised"])
    perceived = event.state.hands_raised
    pieces = [
        fmt.hand_raise.format(name=display_name(source, p)) for p in sorted(world - perceived)
    ]
    pieces += [
        fmt.hand_lower.format(name=display_name(source, p)) for p in sorted(perceived - world)
    ]
    return " ".join([*pieces, marker])


def _interruption(source: Transcript | TranscriptCore, event: Event, fmt: TextFormat) -> str:
    """La balise qui clôt une locution interrompue — sa fin n'est pas une fin
    naturelle (spec I.2) ; rien pour une locution achevée ou en cours."""
    if event.end is None or event.end.cause is EndCause.STOP_SPEAKING:
        return ""
    template = {
        EndCause.TAKE_FLOOR: fmt.cut_by_take_floor,
        EndCause.START_SILENCE: fmt.cut_by_start_silence,
        EndCause.ASIDE_START: fmt.cut_by_aside_start,
        EndCause.ASIDE_ADD: fmt.cut_by_aside_change,
        EndCause.ASIDE_REMOVE: fmt.cut_by_aside_change,
        EndCause.ASIDE_END: fmt.cut_by_aside_end,
    }[event.end.cause]
    return template.format(name=display_name(source, event.end.author))


def _render_event(
    source: Transcript | TranscriptCore,
    event: Event,
    participant_id: str,
    fmt: TextFormat,
) -> str | None:
    """Rendu d'un événement porté par la copie, en entier."""
    if participant_id not in event.visibility:
        raise ValueError("la copie porte un événement invisible du participant")
    match event.type:
        case EventType.LOCUTION:
            head = fmt.locution.format(name=display_name(source, event.speaker))
            body = _splice(source, event, event.text, participant_id, fmt)
            return " ".join(p for p in (head, body, _interruption(source, event, fmt)) if p)
        case EventType.SILENCE:
            return _render_silence(source, event, participant_id, fmt)
        case EventType.ASIDE_START:
            names = _names(source, event.payload.get("participants", []))
            return fmt.aside_start.format(names=names)
        case EventType.ASIDE_ADD_PARTICIPANT:
            name = display_name(source, event.payload.get("participant", ""))
            return _missed_hands(source, event, fmt, fmt.aside_add.format(name=name))
        case EventType.ASIDE_REMOVE_PARTICIPANT:
            name = display_name(source, event.payload.get("participant", ""))
            return fmt.aside_remove.format(name=name)
        case EventType.ASIDE_END:
            return _missed_hands(source, event, fmt, fmt.aside_end)
    raise ValueError(f"événement non rendu : {event.type}")


def render_event(
    source: Transcript | TranscriptCore,
    event: Event,
    participant_id: str,
    fmt: TextFormat = TextFormat(),
) -> str | None:
    """Rendu texte d'un seul événement porté par la copie (rien pour un slot
    `SKIP`)."""
    if event.type is EventType.SKIP:
        return None
    return _render_event(source, event, participant_id, fmt)


def render_annotation(
    source: Transcript | TranscriptCore, annotation: Annotation, fmt: TextFormat = TextFormat()
) -> str:
    """Rendu texte d'une annotation (sa balise)."""
    return _annotation_text(annotation, source, fmt)


def event_prefix(event: Event, boundary: int) -> Event:
    """Copie de l'événement réduite à ses `boundary` premiers ticks, comme une
    troncature au marqueur (conception 2.4) : texte et bornes d'une locution,
    durée d'un silence, annotations des ticks avant la frontière ; un
    événement raccourci perd sa fin. L'événement d'origine est inchangé."""
    if boundary >= event.duration_ticks:
        return event
    if boundary < 1 or event.type not in (EventType.LOCUTION, EventType.SILENCE):
        raise ValueError(f"frontière {boundary} invalide pour un préfixe de {event.type}")
    annotations = {k: v for k, v in event.annotations.items() if k < boundary}
    if event.type is EventType.LOCUTION:
        return replace(
            event,
            text=event.text[: event.cuts[boundary - 1]],
            cuts=event.cuts[:boundary],
            duration_ticks=boundary,
            annotations=annotations,
            end=None,
        )
    return replace(event, duration_ticks=boundary, annotations=annotations, end=None)


def render_view(
    replica: TranscriptCore, participant_id: str, fmt: TextFormat = TextFormat()
) -> str:
    """Rendu texte de la copie d'un participant (spec I.1, conception 2.9) :
    chaque événement porté est rendu en entier, les slots `SKIP` ne rendent
    rien. La copie ne contient déjà que ce que le moteur a transmis au
    participant ; la présentation n'affiche en plus que les annotations
    visibles de lui.
    """
    pieces = []
    for event in replica.events:
        if event.type is EventType.SKIP:
            continue
        piece = _render_event(replica, event, participant_id, fmt)
        if piece:
            pieces.append(piece)
    return fmt.event_separator.join(pieces)
