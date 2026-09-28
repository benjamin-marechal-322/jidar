from dataclasses import dataclass

from .model import (
    REVEAL_EVENT_AND_PARTICIPANTS,
    REVEAL_EVENT_ONLY,
    REVEAL_NONE,
    Event,
    EventType,
    Marker,
    Participant,
    Transcript,
)


@dataclass
class ProjectedEvent:
    event: Event
    projected_ticks: int | None = None
    reveal_level: str | None = None


class ParticipantView:
    """Projection structurelle append-only du transcript pour un participant.

    Seuls les événements visibles par le participant sont projetés. La vue
    d'un participant humain ne reçoit que du contenu commité : le présent
    partagé du transcript borne le présent du participant (A.14) ; le
    contexte de simulation d'un participant LLM inclut la zone spéculative
    et est construit par le moteur depuis le transcript (III.2–III.3, A.17).
    Les annotations d'un événement ne sont pas stockées dans la vue : la
    présentation les lit vivement sur l'événement, filtrées par la visibilité
    du participant au moment du rendu (A.4, A.17) — une annotation ajoutée
    après la projection de l'événement apparaît quand le présent de la vue
    l'atteint.
    La vue grandit par ajout en fin (contrainte KV cache, spec III.6) ; la seule
    exception est la troncature au marqueur de présent, qui modélise une coupure
    de locution (spec I.4).

    Les index d'événement (marqueur, troncature, lecture) sont exprimés dans
    l'espace de la vue — index du projeté — et non dans celui du transcript :
    les événements invisibles n'y occupent pas de place.

    Le présent de la vue démarre au tick 0 du projeté (fail-closed) : la
    présentation ne rend que les ticks diffusés par `extend_locution` /
    `advance_silence`, qui sont monotones — `truncate_to` est le seul recul
    (coupure de locution, I.4, A.17).
    """

    def __init__(self, transcript: Transcript, participant_id: str):
        self._transcript = transcript
        self._participant_id = participant_id
        self._participant = transcript.participant(participant_id)
        self._events: list[ProjectedEvent] = []
        self._marker = Marker(event_index=-1, tick=0)

    @property
    def transcript(self) -> Transcript:
        return self._transcript

    @property
    def participant(self) -> Participant:
        return self._participant

    @property
    def events(self) -> list[ProjectedEvent]:
        return list(self._events)

    def marker(self) -> Marker:
        return self._marker

    def is_visible(self, visibility: frozenset[str]) -> bool:
        return self._participant_id in visibility

    def apply_event(self, event_index: int) -> bool:
        """Projette un événement principal. Renvoie False s'il est invisible.

        Le présent de la vue démarre au tick 0 du projeté (fail-closed) : la
        présentation ne rend que les ticks diffusés ; le moteur avance le
        présent par `extend_locution` / `advance_silence` (A.17).

        Un absent d'un aparté ne perçoit rien en temps réel (spec I.8) : seul
        l'événement de fin d'aparté peut lui projeter un marqueur de révélation.
        """
        event = self._transcript.event(event_index)
        if self.is_visible(event.visibility):
            projected_ticks = 0 if event.type is EventType.LOCUTION else None
            self._events.append(ProjectedEvent(event, projected_ticks))
            self._marker = Marker(len(self._events) - 1, 0)
            return True
        if event.type is EventType.ASIDE_END:
            level = event.payload.get("reveal_level", REVEAL_NONE)
            if level in (REVEAL_EVENT_ONLY, REVEAL_EVENT_AND_PARTICIPANTS):
                self._events.append(ProjectedEvent(event, None, level))
                self._marker = Marker(len(self._events) - 1, 0)
                return True
        return False

    def extend_locution(self, up_to_tick: int) -> None:
        """Avance le présent de la vue dans la dernière locution projetée
        (diffusion tick par tick, III.1, A.17).

        Monotone : le présent de la vue ne recule pas — la seule exception
        est la troncature au marqueur (`truncate_to`, coupure de locution
        I.4).
        """
        if not self._events:
            raise ValueError("la vue n'a pas encore projeté d'événement")
        projected = self._events[-1]
        event = projected.event
        if event.type is not EventType.LOCUTION:
            raise ValueError("le dernier événement projeté n'est pas une locution")
        total = event.duration_ticks
        if not 0 <= up_to_tick <= total:
            raise ValueError("nombre de ticks hors de la locution")
        if up_to_tick < (projected.projected_ticks or 0):
            raise ValueError("le présent de la vue ne recule pas (sauf troncature)")
        projected.projected_ticks = up_to_tick
        self._marker = Marker(len(self._events) - 1, up_to_tick)

    def advance_silence(self, up_to_tick: int) -> None:
        """Avance le présent de la vue dans le dernier silence projeté
        (A.13, A.17).

        Monotone : le présent de la vue ne recule pas — la seule exception
        est la troncature au marqueur (`truncate_to`, coupure de locution
        I.4).
        """
        if not self._events:
            raise ValueError("la vue n'a pas encore projeté d'événement")
        projected = self._events[-1]
        event = projected.event
        if event.type is not EventType.SILENCE:
            raise ValueError("le dernier événement projeté n'est pas un silence")
        if up_to_tick < 0:
            raise ValueError("nombre de ticks négatif")
        if up_to_tick > event.duration_ticks:
            raise ValueError("le silence est déjà terminé")
        if up_to_tick < self._marker.tick:
            raise ValueError("le présent de la vue ne recule pas (sauf troncature)")
        self._marker = Marker(len(self._events) - 1, up_to_tick)

    def truncate_to(self, marker: Marker) -> None:
        """Coupure : avance le présent de la vue au marqueur. Le texte et les
        annotations de l'événement sont tronqués par `delete_after` du
        transcript (A.17) ; la présentation ne rend que les annotations dont
        le tick est diffusé. Seule opération autorisée à reculer le présent
        de la vue (I.4)."""
        index, tick = marker.event_index, marker.tick
        if index < 0 or index >= len(self._events):
            raise ValueError("marqueur hors de la vue")
        projected = self._events[index]
        event = projected.event
        if event.type is not EventType.LOCUTION:
            raise ValueError("l'événement n'est pas une locution")
        total = event.duration_ticks
        if not 0 <= tick <= total:
            raise ValueError("nombre de ticks hors de la locution")
        projected.projected_ticks = tick
        self._marker = marker

    def locution_text_up_to(self, event_index: int) -> str:
        projected = self._events[event_index]
        event = projected.event
        if event.type is not EventType.LOCUTION:
            raise ValueError("l'événement n'est pas une locution")
        ticks_count = projected.projected_ticks
        if ticks_count is None or ticks_count >= event.duration_ticks:
            return event.text
        boundaries = [0, *event.cuts, len(event.text)]
        return event.text[: boundaries[ticks_count]]

    def silence_elapsed_ticks(self, event_index: int) -> int:
        """Ticks écoulés d'un silence : le présent (marqueur) tant que le
        silence est le dernier événement projeté de la vue, la durée finale
        une fois un événement suivant projeté (A.13/A.15). La spéculation
        non projetée du transcript ne fait pas basculer la durée."""
        projected = self._events[event_index]
        event = projected.event
        if event.type is not EventType.SILENCE:
            raise ValueError("l'événement n'est pas un silence")
        if self._events[-1].event is event:
            return self._marker.tick
        return event.duration_ticks
