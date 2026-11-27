"""Présentation : rendu texte de la copie d'un participant (conception 2.9)."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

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
from .pacing import SILENCE_TICK_DURATION, silence_ticks


def format_seconds(seconds: float) -> str:
    """Une durée en secondes, au dixième, virgule décimale (convention
    française) : `2,3`."""
    return f"{seconds:.1f}".replace(".", ",")


@dataclass(frozen=True)
class TextFormat:
    """Gabarits du format texte par défaut (conception 2.9). La présentation est
    interchangeable : un autre consommateur fournit son propre format. Dans
    `silence`, `{seconds}` reçoit la durée déjà écrite (`format_seconds`).
    """

    locution: str = "[{name} parle]"
    silence: str = "[Silence {seconds} s]"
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


#: Le filtre des annotations rendues : celles que voit un participant, ou
#: toutes (vue d'ensemble).
Shown = Callable[[Annotation], bool]


def _seen_by(participant_id: str) -> Shown:
    return lambda annotation: participant_id in annotation.visibility


def _everything(annotation: Annotation) -> bool:
    return True


def _splice(
    source: Transcript | TranscriptCore,
    event: Event,
    text: str,
    shown: Shown,
    fmt: TextFormat,
) -> str:
    """Insère dans le texte d'une locution les annotations rendues (`shown`),
    à la frontière qu'elles ferment (la borne de leur tick), celles d'une même
    frontière par ordre d'auteur.
    """
    pieces: list[str] = []
    prev = 0
    for position, annotations in event.annotations.items():
        anchor = event.cuts[position]
        visible = sorted((a for a in annotations if shown(a)), key=lambda a: a.author)
        if not visible:
            continue
        pieces.append(text[prev:anchor].rstrip())
        for annotation in visible:
            pieces.append(_annotation_text(annotation, source, fmt))
        prev = anchor
    pieces.append(text[prev:].lstrip())
    return " ".join(p for p in pieces if p)


def render_silence(
    source: Transcript | TranscriptCore,
    event: Event,
    participant_id: str,
    fmt: TextFormat = TextFormat(),
    start: int = 0,
    stop: int | None = None,
) -> str:
    """Rendu d'un silence entre deux de ses frontières, `start` et `stop`
    (tout le silence par défaut ; spec I.5) : une annotation visible coupe
    le silence à sa frontière — le silence écoulé, la balise, puis le
    silence qui reprend (`[Silence 2,3 s] [Benjamin lève la main]
    [Silence 1,0 s]`). Seuls les ticks de silence comptent, pas le tick
    d'ouverture : une portion de 0 s ne rend rien, un silence de 0 s sans
    annotation visible non plus. Une annotation invisible du participant ne
    coupe rien."""
    return _silence(source, event, _seen_by(participant_id), fmt, start, stop)


def _silence(
    source: Transcript | TranscriptCore,
    event: Event,
    shown: Shown,
    fmt: TextFormat,
    start: int = 0,
    stop: int | None = None,
    notes: Mapping[int, Sequence[str]] | None = None,
) -> str:
    """Le silence entre deux frontières, coupé par les annotations rendues
    (`shown`) et par les notes (vue d'ensemble : textes rendus tels quels, par
    frontière), à leur frontière ; à une même frontière, les annotations,
    puis les notes. Une note au-delà de `stop` se rend à `stop`."""
    stop = event.duration_ticks if stop is None else stop
    marks: dict[int, list[str]] = {}
    for position, annotations in event.annotations.items():
        boundary = position + 1
        if not start < boundary <= stop:
            continue
        visible = sorted((a for a in annotations if shown(a)), key=lambda a: a.author)
        if visible:
            marks.setdefault(boundary, []).extend(
                _annotation_text(annotation, source, fmt) for annotation in visible
            )
    for boundary, texts in (notes or {}).items():
        if boundary >= start and texts:
            marks.setdefault(min(boundary, stop), []).extend(texts)
    pieces: list[str] = []
    elapsed = silence_ticks(start)
    for boundary in sorted(marks):
        if silence_ticks(boundary) > elapsed:
            seconds = (silence_ticks(boundary) - elapsed) * SILENCE_TICK_DURATION
            pieces.append(fmt.silence.format(seconds=format_seconds(seconds)))
        pieces.extend(marks[boundary])
        elapsed = max(elapsed, silence_ticks(boundary))
    if silence_ticks(stop) > elapsed:
        seconds = (silence_ticks(stop) - elapsed) * SILENCE_TICK_DURATION
        pieces.append(fmt.silence.format(seconds=format_seconds(seconds)))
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
    par l'événement, par ordre d'auteur (spec I.2). Aucun écart pour qui a
    suivi l'aparté, ni dans la vue d'ensemble, qui ne manque rien."""
    if "hands_raised" not in event.payload:
        return marker
    world = frozenset(event.payload["hands_raised"])
    perceived = event.state.hands_raised
    pieces = [
        (fmt.hand_raise if author in world else fmt.hand_lower).format(
            name=display_name(source, author)
        )
        for author in sorted(world ^ perceived)
    ]
    return " ".join([*pieces, marker])


def _interruption(source: Transcript | TranscriptCore, event: Event, fmt: TextFormat) -> str:
    """La balise qui clôt une locution interrompue — sa fin n'est pas une fin
    naturelle (spec I.2) ; rien pour une locution achevée ou en cours. Une
    locution sans texte que son locuteur a terminée se clôt comme s'il
    s'était interrompu (conception 2.9)."""
    if event.end is None:
        return ""
    if event.end.cause is EndCause.STOP_SPEAKING:
        if event.text:
            return ""
        return fmt.cut_by_start_silence.format(name=display_name(source, event.end.author))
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
) -> str:
    """Rendu d'un événement porté par la copie, en entier."""
    if participant_id not in event.visibility:
        raise ValueError("la copie porte un événement invisible du participant")
    return _render_shown(source, event, _seen_by(participant_id), fmt)


def _render_shown(
    source: Transcript | TranscriptCore,
    event: Event,
    shown: Shown,
    fmt: TextFormat,
    overview: bool = False,
    notes: Mapping[int, Sequence[str]] | None = None,
) -> str:
    """Rendu d'un événement en entier, avec les annotations rendues
    (`shown`). Vue d'ensemble (`overview`) : pas de changements de main
    manqués ; les notes coupent un silence à leur frontière, et suivent tout
    autre événement."""
    match event.type:
        case EventType.LOCUTION:
            head = fmt.locution.format(name=display_name(source, event.speaker))
            body = _splice(source, event, event.text, shown, fmt)
            text = " ".join(p for p in (head, body, _interruption(source, event, fmt)) if p)
        case EventType.SILENCE:
            return _silence(source, event, shown, fmt, notes=notes)
        case EventType.ASIDE_START:
            names = _names(source, event.payload.get("participants", []))
            text = fmt.aside_start.format(names=names)
        case EventType.ASIDE_ADD_PARTICIPANT:
            name = display_name(source, event.payload.get("participant", ""))
            marker = fmt.aside_add.format(name=name)
            text = marker if overview else _missed_hands(source, event, fmt, marker)
        case EventType.ASIDE_REMOVE_PARTICIPANT:
            name = display_name(source, event.payload.get("participant", ""))
            text = fmt.aside_remove.format(name=name)
        case EventType.ASIDE_END:
            text = fmt.aside_end if overview else _missed_hands(source, event, fmt, fmt.aside_end)
        case _:
            raise ValueError(f"événement non rendu : {event.type}")
    notes = notes or {}
    return " ".join([text, *(note for boundary in sorted(notes) for note in notes[boundary])])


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


def render_view(
    replica: TranscriptCore, participant_id: str, fmt: TextFormat = TextFormat()
) -> str:
    """Rendu texte de la copie d'un participant (spec I.1, conception 2.9) :
    chaque événement porté est rendu en entier, les slots `SKIP` ne rendent
    rien. La copie ne contient déjà que ce que le moteur a transmis au
    participant ; la présentation n'affiche en plus que les annotations
    visibles de lui.
    """
    rendered = (
        _render_event(replica, event, participant_id, fmt)
        for event in replica.events
        if event.type is not EventType.SKIP
    )
    return fmt.event_separator.join(text for text in rendered if text)


def render_overview(
    source: Transcript | TranscriptCore,
    fmt: TextFormat = TextFormat(),
    notes: Mapping[tuple[int, int], Sequence[str]] | None = None,
) -> str:
    """Vue d'ensemble de la conversation (démos, expériences), que nul
    participant ne perçoit en entier : tous les événements et toutes les
    annotations, quelle que soit leur visibilité (contenu des apartés,
    demandes d'aparté), au format des vues (conception 2.9), sans les
    changements de main manqués, propres à la vue d'un absent. `notes` :
    des textes rendus tels quels à un marqueur `(index, frontière)` — les
    pensées des participants LLM, par exemple —, qui coupent un silence à
    leur frontière comme une annotation et suivent tout autre événement ;
    les notes au-delà du dernier événement finissent la vue. Les slots
    `SKIP` ne rendent rien, sinon leurs notes."""
    by_event: dict[int, dict[int, list[str]]] = {}
    for (index, boundary), texts in (notes or {}).items():
        by_event.setdefault(index, {}).setdefault(boundary, []).extend(texts)

    def flat(marks: Mapping[int, Sequence[str]]) -> list[str]:
        return [note for boundary in sorted(marks) for note in marks[boundary]]

    lines = []
    for index, event in enumerate(source.events):
        marks = by_event.pop(index, {})
        if event.type is EventType.SKIP:
            lines.append(" ".join(flat(marks)))
        else:
            lines.append(_render_shown(source, event, _everything, fmt, overview=True,
                                       notes=marks))
    lines.extend(note for index in sorted(by_event) for note in flat(by_event[index]))
    return fmt.event_separator.join(line for line in lines if line)
