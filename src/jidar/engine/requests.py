"""Les requêtes des humains en cours (spec II.5, conception 3.4, 4.1) :
leurs réponses — recevable, irrecevable, achevée — et, pour chaque requête
recevable, ce qu'elle attend pour être achevée."""

import logging
from collections.abc import Callable
from dataclasses import dataclass

from jidar.protocol import (
    Completion,
    CompletionResult,
    EngineMessage,
    EngineMessageType,
    Outcome,
    Reply,
    TextTicks,
)
from jidar.transcript import AnnotationType, EndCause, Transcript

from .actions import AXES, Refusal

logger = logging.getLogger(__name__)

#: L'axe de l'état déclaré que pose ou lève chaque annotation de geste.
_AXIS_OF = {**{axis: axis for axis in AXES}, **{clear: axis for axis, clear in AXES.items()}}

#: Envoie un message numéroté à un participant réactif, et le renvoie.
Send = Callable[[str, EngineMessageType, Reply], EngineMessage]


@dataclass
class _Text:
    """Un texte recevable : son total de ticks et sa place dans le
    transcript — l'événement et son premier tick —, ou aucune tant qu'il est
    gardé derrière une coupure que le présent n'a pas dépassée (conception
    4.1)."""

    participant_id: str
    seq: int
    total: int
    place: tuple[int, int] | None


@dataclass(frozen=True)
class _End:
    """Une fin de parole recevable, et la locution qu'elle termine."""

    participant_id: str
    seq: int
    event_index: int
    cause: EndCause


@dataclass(frozen=True)
class _Cut:
    """Une coupure humaine appliquée, à la fin de l'événement `event_index`."""

    participant_id: str
    seq: int
    event_index: int


class RequestBook:
    """Les réponses aux requêtes humaines et les requêtes en cours. Chaque
    réponse envoyée est gardée : un doublon de requête la reçoit de nouveau,
    telle quelle (conception 3.4)."""

    def __init__(self, send: Send):
        self._send = send
        self._replies: dict[tuple[str, int], list[EngineMessage]] = {}
        self._texts: list[_Text] = []
        self._ends: dict[str, _End] = {}
        self._cuts: list[_Cut] = []
        self._gestures: dict[tuple[str, AnnotationType], int] = {}

    # --- Réponses ------------------------------------------------------------

    def accept(self, participant_id: str, seq: int) -> None:
        self._reply(participant_id, Reply(seq, Outcome.ACCEPTED))

    def reject(self, participant_id: str, seq: int, refusal: Refusal) -> None:
        """Une requête irrecevable : journalisée en info (conception 4.6) —
        c'est souvent une situation normale, un humain qui a perdu la parole
        et tape encore."""
        logger.info("requête n° %d de %s irrecevable : %s", seq, participant_id, refusal)
        reply = Reply(seq, Outcome.REJECTED, refusal.reason, refusal.detail)
        self._reply(participant_id, reply)

    def complete(self, participant_id: str, seq: int, completion: Completion) -> None:
        self._reply(participant_id, Reply(seq, Outcome.COMPLETED, completion=completion))

    def resend(self, participant_id: str, seq: int) -> list[EngineMessage]:
        """Les réponses déjà envoyées à la requête n° `seq`, à renvoyer telles
        quelles."""
        return list(self._replies.get((participant_id, seq), []))

    def _reply(self, participant_id: str, reply: Reply) -> None:
        message = self._send(participant_id, EngineMessageType.REPLY, reply)
        self._replies.setdefault((participant_id, reply.request), []).append(message)

    # --- Ce que les requêtes attendent ---------------------------------------

    def text_placed(
        self, participant_id: str, seq: int, event_index: int, first: int, count: int
    ) -> None:
        """Un texte ajouté à la locution `event_index`, à partir du tick
        `first` ; s'il était gardé, il a désormais sa place."""
        for text in self._texts:
            if (text.participant_id, text.seq) == (participant_id, seq):
                text.total, text.place = count, (event_index, first)
                return
        self._texts.append(_Text(participant_id, seq, count, (event_index, first)))

    def text_held(self, participant_id: str, seq: int, total: int) -> None:
        """Un texte gardé derrière une coupure que le présent n'a pas
        dépassée, sans place."""
        self._texts.append(_Text(participant_id, seq, total, None))

    def texts_dropped(self, participant_id: str, seqs: list[int]) -> None:
        """Des textes gardés que la coupure, diffusée, a jetés en entier."""
        for text in [t for t in self._texts if t.participant_id == participant_id]:
            if text.place is None and text.seq in seqs:
                self._texts.remove(text)
                ticks = TextTicks(0, text.total, text.total)
                self.complete(participant_id, text.seq, Completion(CompletionResult.DONE, ticks))

    def end(self, participant_id: str, seq: int, event_index: int, cause: EndCause) -> None:
        self._ends[participant_id] = _End(participant_id, seq, event_index, cause)

    def end_cancelled(self, participant_id: str) -> None:
        """La fin de parole de l'humain est annulée par sa prise de parole."""
        end = self._ends.pop(participant_id, None)
        if end is not None:
            self.complete(participant_id, end.seq, Completion(CompletionResult.NO_EFFECT))

    def cut(self, participant_id: str, seq: int, event_index: int) -> None:
        self._cuts.append(_Cut(participant_id, seq, event_index))

    def gesture(self, participant_id: str, seq: int, axis: AnnotationType) -> None:
        """Un geste recevable. S'il ramène l'axe à l'état inscrit avant que le
        présent ait atteint le geste qui l'attendait, il l'annule (spec
        II.1) : les deux sont achevés aussitôt."""
        waiting = self._gestures.pop((participant_id, axis), None)
        if waiting is None:
            self._gestures[(participant_id, axis)] = seq
            return
        cancelled = Completion(CompletionResult.CANCELLED, cancelled_by=seq)
        self.complete(participant_id, waiting, cancelled)
        self.complete(participant_id, seq, Completion(CompletionResult.NO_EFFECT))

    def annotation_diffused(self, author: str, type: AnnotationType) -> None:
        """Le présent atteint une annotation : le geste qui l'attendait est
        inscrit."""
        axis = _AXIS_OF.get(type)
        seq = self._gestures.pop((author, axis), None)
        if seq is not None:
            self.complete(author, seq, Completion(CompletionResult.INSCRIBED))

    def present_moved(self, transcript: Transcript) -> None:
        """Achève ce que le présent a atteint, ou n'atteindra plus : les
        coupures diffusées, les fins de parole et les textes dont la locution
        est diffusée jusqu'au bout ou jusqu'à sa fin."""
        present = transcript.present
        for cut in [c for c in self._cuts if present.event_index > c.event_index]:
            self._cuts.remove(cut)
            self.complete(cut.participant_id, cut.seq, Completion(CompletionResult.DONE))
        for end in [e for e in self._ends.values() if present.event_index > e.event_index]:
            del self._ends[end.participant_id]
            actual = transcript.event(end.event_index).end
            done = actual is not None and (actual.cause, actual.author) == (
                end.cause,
                end.participant_id,
            )
            result = CompletionResult.DONE if done else CompletionResult.NO_EFFECT
            self.complete(end.participant_id, end.seq, Completion(result))
        for text in [t for t in self._texts if t.place is not None]:
            event_index, first = text.place
            last = first + text.total
            if present.event_index > event_index:
                # la locution est diffusée jusqu'à sa fin : le reste est jeté
                kept = transcript.event(event_index).duration_ticks - first
                diffused = min(max(kept, 0), text.total)
            elif present.event_index == event_index and present.boundary >= last:
                diffused = text.total
            else:
                continue
            self._texts.remove(text)
            ticks = TextTicks(diffused, text.total - diffused, text.total)
            self.complete(text.participant_id, text.seq, Completion(CompletionResult.DONE, ticks))
