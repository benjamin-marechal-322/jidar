"""Vue d'ensemble d'une conversation (conception 2.9) : ce que nul
participant ne perçoit en entier, pour les démos et les expériences — en
texte, ou en lignes de morceaux datés, que la visionneuse colore selon la
frontière choisie (conception 8)."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .model import Event, EventType, Transcript, TranscriptCore
from .pacing import SILENCE_TICK_DURATION, silence_ticks
from .presentation import (
    TextFormat,
    _annotation_text,
    _closing,
    _everything,
    _interruption,
    _render_shown,
    display_name,
    format_seconds,
)

#: L'indentation des lignes d'un silence.
OVERVIEW_INDENT = "    "


@dataclass(frozen=True)
class ThoughtNote:
    """Une pensée (spec III.4) : celle de `author`, dans le silence où elle a
    lieu, de la frontière `start`, un texte par tick (`ticks`) ; `closed`
    quand elle est finie."""

    author: str
    start: int
    ticks: tuple[str, ...]
    closed: bool = True

    @property
    def stop(self) -> int:
        """La frontière où s'arrêtent ses ticks."""
        return self.start + len(self.ticks)


@dataclass(frozen=True)
class Span:
    """Un morceau de la vue d'ensemble, et la frontière `(event, boundary)` où
    il entre dans le passé : dès elle pour ce qu'un tick diffuse — un tick de
    locution ou de pensée, l'ouverture d'un événement —, au-delà d'elle
    (`strict`) pour une action à cette frontière — une annotation, la fin
    d'une locution coupée —, qu'une décision à cette frontière ne voit pas
    (spec III.2). `author` : le participant dont il vient, s'il y en a un."""

    text: str
    event: int
    boundary: int
    strict: bool = False
    author: str | None = None


Line = list[Span]


def _seconds_at(boundary: int) -> str:
    """L'instant d'une frontière de silence, depuis son début."""
    return format_seconds(silence_ticks(boundary) * SILENCE_TICK_DURATION)


def _bare(tag: str) -> str:
    """Une balise sans ses crochets."""
    return tag.removeprefix("[").removesuffix("]")


def _cut(
    text: str, start: int, stop: int, ends: Sequence[int], event: int, first: int,
    author: str | None,
) -> list[Span]:
    """Les morceaux de `text[start:stop]`, un par tick : le tick `k` finit à
    `ends[k]` et entre dans le passé à la frontière `first + k` ; ce qui
    dépasserait le dernier tick va avec lui."""
    spans = []
    previous = 0
    for k, end in enumerate(ends):
        if k == len(ends) - 1:
            end = max(end, stop)
        piece = text[max(start, previous):min(stop, end)]
        if piece:
            spans.append(Span(piece, event, first + k, author=author))
        previous = end
    return spans


def _joined(pieces: Sequence[Line]) -> Line:
    """Les morceaux non vides mis bout à bout, séparés par une espace (comme
    les vues), l'espace datée comme le morceau qu'elle précède."""
    line: Line = []
    for piece in (p for p in pieces if p):
        if line:
            line.append(Span(" ", piece[0].event, piece[0].boundary, piece[0].strict))
        line.extend(piece)
    return line


def _locution(source: Transcript | TranscriptCore, index: int, event: Event,
              fmt: TextFormat) -> Line:
    """Une locution, comme dans les vues (conception 2.9) : son en-tête, son
    texte tick par tick, les annotations à la frontière qu'elles ferment,
    puis la balise de sa fin si elle a été coupée."""
    speaker = event.speaker
    text = event.text
    ends = list(event.cuts[1:]) or [len(text)]

    def body(start: int, stop: int) -> Line:
        return _cut(text, start, stop, ends, index, 2, speaker)

    pieces: list[Line] = [
        [Span(fmt.locution.format(name=display_name(source, speaker)), index, 1,
              author=speaker)]
    ]
    previous = 0
    for position, annotations in event.annotations.items():
        anchor = event.cuts[position]
        visible = sorted(annotations, key=lambda a: a.author)
        if not visible:
            continue
        pieces.append(body(previous, previous + len(text[previous:anchor].rstrip())))
        pieces.extend(
            [Span(_annotation_text(a, source, fmt), index, position + 1, True, a.author)]
            for a in visible
        )
        previous = anchor
    rest = text[previous:]
    pieces.append(body(previous + len(rest) - len(rest.lstrip()), len(text)))
    interruption = _interruption(source, event, fmt)
    if interruption:
        pieces.append([Span(interruption, index, event.duration_ticks, True,
                            event.end.author)])
    return _joined(pieces)


def _thought_lines(
    source: Transcript | TranscriptCore, index: int, thoughts: Sequence[ThoughtNote]
) -> list[Line]:
    """Les pensées rattachées à l'événement `index`, une ligne chacune, par
    auteur dans l'ordre de la table puis par début : l'intervalle et
    l'auteur, puis le texte tick par tick ; « … » au bout d'une pensée pas
    finie."""
    order = {pid: rank for rank, pid in enumerate(source.participants)}
    lines = []
    for note in sorted(thoughts, key=lambda t: (order.get(t.author, len(order)), t.start)):
        label = (f"{OVERVIEW_INDENT}[{_seconds_at(note.start)} s -> {_seconds_at(note.stop)} s : "
                 f"{display_name(source, note.author)} pense] ")
        line = [Span(label, index, note.start + 1, author=note.author)]
        joined = "".join(note.ticks)
        ends, total = [], 0
        for tick in note.ticks:
            total += len(tick)
            ends.append(total)
        start = len(joined) - len(joined.lstrip())
        line += _cut(joined, start, len(joined.rstrip()), ends or [0], index, note.start + 1,
                     note.author)
        if not note.closed:
            line.append(Span(" …", index, note.stop, author=note.author))
        lines.append(line)
    return lines


def _silence(
    source: Transcript | TranscriptCore, index: int, event: Event, fmt: TextFormat,
    thoughts: Sequence[ThoughtNote],
) -> list[Line]:
    """Un silence, sur plusieurs lignes : sa durée, puis, en retrait, une ligne
    par annotation, dans l'ordre, à l'instant de la frontière qu'elle ferme,
    puis une ligne par pensée. Rien pour un silence de 0 s sans annotation ni
    pensée."""
    seconds = silence_ticks(event.duration_ticks) * SILENCE_TICK_DURATION
    marks = [
        [Span(f"{OVERVIEW_INDENT}[{_seconds_at(boundary)} s : "
              f"{_bare(_annotation_text(annotation, source, fmt))}]",
              index, boundary, True, annotation.author)]
        for boundary, annotations in _closing(event, _everything, 0, event.duration_ticks)
        for annotation in annotations
    ]
    lines = marks + _thought_lines(source, index, thoughts)
    if not seconds and not lines:
        return []
    return [[Span(fmt.silence.format(seconds=format_seconds(seconds)), index, 1)], *lines]


def overview_lines(
    source: Transcript | TranscriptCore,
    fmt: TextFormat = TextFormat(),
    thoughts: Mapping[int, Sequence[ThoughtNote]] | None = None,
) -> list[Line]:
    """La vue d'ensemble en lignes de morceaux datés (`Span`) : tous les
    événements et toutes les annotations, quelle que soit leur visibilité
    (contenu des apartés, demandes d'aparté), sans les changements de main
    manqués, propres à la vue d'un absent ; `thoughts` : les pensées des
    participants, par index du silence où elles ont lieu. Une locution tient
    sur une ligne, comme dans les vues (conception 2.9) ; un silence, sur
    plusieurs : sa durée, puis, en retrait, ses annotations à leur instant et
    ses pensées, de leur début à leur fin, par auteur. Les pensées d'un autre
    événement le suivent, celles d'au-delà du dernier finissent la vue. Les
    slots `SKIP` ne rendent rien, sinon leurs pensées."""
    remaining = dict(thoughts or {})
    lines: list[Line] = []
    for index, event in enumerate(source.events):
        notes = remaining.pop(index, ())
        match event.type:
            case EventType.SILENCE:
                lines += _silence(source, index, event, fmt, notes)
                continue
            case EventType.LOCUTION:
                lines.append(_locution(source, index, event, fmt))
            case EventType.SKIP:
                pass
            case _:
                text = _render_shown(source, event, _everything, fmt, overview=True)
                lines.append([Span(text, index, 1)])
        lines += _thought_lines(source, index, notes)
    for index in sorted(remaining):
        lines += _thought_lines(source, index, remaining[index])
    return [line for line in lines if line]


def render_overview(
    source: Transcript | TranscriptCore,
    fmt: TextFormat = TextFormat(),
    thoughts: Mapping[int, Sequence[ThoughtNote]] | None = None,
) -> str:
    """La vue d'ensemble en texte (`overview_lines`), une ligne par ligne :

    ```
    [Silence 15,3 s]
        [0,4 s : Zorro annule sa demande d'aparté]
        [1,4 s : Yoko demande un aparté]
        [1,5 s -> 10,0 s : Yoko pense] J'aimerais…
        [1,1 s -> 5,6 s : Zorro pense] Humm… Il faudrait…
    ```
    """
    return fmt.event_separator.join(
        "".join(span.text for span in line) for line in overview_lines(source, fmt, thoughts)
    )
