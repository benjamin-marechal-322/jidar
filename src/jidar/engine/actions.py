"""Règles des actions des participants (spec I.6, I.7, conception 4.4) :
nature, lieu permis, validité contre l'état du jeu."""

from dataclasses import dataclass
from typing import Any

from jidar.protocol import Action, RejectReason
from jidar.transcript import (
    AnnotationType,
    Event,
    EventType,
    GameState,
    Marker,
    ParticipantRole,
    Transcript,
    is_word_boundary,
)

#: Les axes de l'état déclaré d'un humain (spec II.1), chacun désigné par
#: l'annotation qui le pose, avec l'annotation qui le lève.
AXES: dict[AnnotationType, AnnotationType] = {
    AnnotationType.HAND_RAISE: AnnotationType.HAND_LOWER,
    AnnotationType.ASIDE_REQUEST: AnnotationType.ASIDE_REQUEST_CANCEL,
}

#: Les actions d'insertion vues comme des bascules : l'axe qu'elles
#: modifient, et si elles le posent ou le lèvent. Ce sont aussi les gestes
#: d'un humain (spec II.1).
TOGGLES: dict[Action, tuple[AnnotationType, bool]] = {
    Action.RAISE_HAND: (AnnotationType.HAND_RAISE, True),
    Action.LOWER_HAND: (AnnotationType.HAND_RAISE, False),
    Action.REQUEST_ASIDE: (AnnotationType.ASIDE_REQUEST, True),
    Action.CANCEL_ASIDE_REQUEST: (AnnotationType.ASIDE_REQUEST, False),
}

#: Les actions d'insertion et l'annotation que chacune produit (spec I.6).
INSERTIONS: dict[Action, AnnotationType] = {
    action: axis if sets else AXES[axis] for action, (axis, sets) in TOGGLES.items()
}

@dataclass(frozen=True)
class Refusal:
    """Pourquoi une action est invalide : la raison, telle que la voie
    réactive la transmet (conception 3.4), et un détail lisible."""

    reason: RejectReason
    detail: str

    def __str__(self) -> str:
        return self.detail


_ALREADY = {
    Action.RAISE_HAND: "la main est déjà levée",
    Action.LOWER_HAND: "la main est déjà baissée",
    Action.REQUEST_ASIDE: "une demande d'aparté est déjà en attente",
    Action.CANCEL_ASIDE_REQUEST: "aucune demande d'aparté en attente",
}

#: Le pilotage d'un aparté (spec I.8) : chaque action et l'événement
#: qu'elle produit.
ASIDE_EVENTS: dict[Action, EventType] = {
    Action.ASIDE_START: EventType.ASIDE_START,
    Action.ASIDE_ADD: EventType.ASIDE_ADD_PARTICIPANT,
    Action.ASIDE_REMOVE: EventType.ASIDE_REMOVE_PARTICIPANT,
    Action.ASIDE_END: EventType.ASIDE_END,
}


def next_word_boundary(event: Event, boundary: int) -> int:
    """La première frontière entre mots à partir de `boundary` (spec II.1) ;
    la fin du texte connu en est toujours une."""
    while not is_word_boundary(event, boundary):
        boundary += 1
    return boundary


def inscribed(state: GameState, axis: AnnotationType) -> frozenset[str]:
    """Les participants pour qui l'axe est posé dans l'état du transcript."""
    if axis is AnnotationType.HAND_RAISE:
        return state.hands_raised
    return state.aside_requests


def is_frozen(transcript: Transcript, participant_id: str, marker: Marker) -> bool:
    """Le participant est-il gelé au marqueur, absent d'un aparté en cours
    (spec I.7) ?"""
    aside = transcript.state_at(marker).aside
    return bool(aside) and participant_id not in aside


def invalid_reason(
    transcript: Transcript,
    author: str,
    action: Action,
    marker: Marker,
    payload: dict[str, Any] | None = None,
) -> Refusal | None:
    """Pourquoi l'action de `author` au marqueur est-elle invalide (spec I.7,
    I.8) ? `None` si elle est valide. L'état considéré est celui du
    marqueur."""
    if marker.event_index < 0:
        return Refusal(RejectReason.BOUNDARY, "aucun événement à cette frontière")
    event = transcript.event(marker.event_index)
    if event.type not in (EventType.LOCUTION, EventType.SILENCE):
        return Refusal(
            RejectReason.BOUNDARY, "aucune action à l'intérieur d'un événement d'aparté"
        )
    if is_frozen(transcript, author, marker):
        return Refusal(RejectReason.FROZEN, "participant gelé par un aparté")
    if action in ASIDE_EVENTS:
        if transcript.participant(author).role is not ParticipantRole.GAME_MASTER:
            return Refusal(
                RejectReason.GAME_MASTER_ONLY, "le pilotage d'un aparté est réservé au MJ"
            )
        try:
            transcript.validate_aside_event(ASIDE_EVENTS[action], dict(payload or {}), marker)
        except ValueError as error:
            return Refusal(RejectReason.ASIDE_STATE, str(error))
        return None
    own_locution = event.type is EventType.LOCUTION and event.speaker == author
    match action:
        case Action.TAKE_FLOOR:
            if own_locution:
                return Refusal(RejectReason.ALREADY_SPEAKING, "le locuteur a déjà la parole")
            return None
        case Action.STOP_SPEAKING:
            return Refusal(
                RejectReason.MALFORMED,
                "la fin naturelle d'une locution LLM est son dernier segment",
            )
        case Action.START_SILENCE:
            if own_locution:
                return None
            return Refusal(
                RejectReason.NOT_SPEAKING,
                "seul le locuteur commence un silence, sur sa propre locution",
            )
        case _:  # une insertion, discrète
            if event.type is EventType.LOCUTION and not is_word_boundary(event, marker.boundary):
                return Refusal(RejectReason.BOUNDARY, "action d'insertion au milieu d'un mot")
            is_set = author in inscribed(transcript.state_at(marker), TOGGLES[action][0])
            return _toggle_reason(transcript, author, action, is_set)


def gesture_invalid_reason(
    transcript: Transcript, author: str, action: Action, declared: frozenset[AnnotationType]
) -> Refusal | None:
    """Pourquoi le geste d'un humain est-il invalide (spec II.1, I.7) ? `None`
    s'il est valide. Il se valide contre son état déclaré — les axes qu'il a
    posés —, au présent. Un humain gelé par un aparté peut faire un geste :
    son état déclaré change, et le transcript s'y conforme à la fin de
    l'aparté (spec II.1)."""
    return _toggle_reason(transcript, author, action, TOGGLES[action][0] in declared)


def _toggle_reason(
    transcript: Transcript, author: str, action: Action, is_set: bool
) -> Refusal | None:
    """Le contrôle commun d'une action qui pose ou lève un axe : le rôle, et
    l'état de l'axe."""
    if action is Action.REQUEST_ASIDE:
        if transcript.participant(author).role is not ParticipantRole.PLAYER:
            return Refusal(
                RejectReason.PLAYERS_ONLY, "la demande d'aparté est réservée aux joueurs"
            )
    if is_set == TOGGLES[action][1]:
        return Refusal(RejectReason.ALREADY_SET, _ALREADY[action])
    return None


def annotation_visibility(
    transcript: Transcript, author: str, type: AnnotationType, event: Event
) -> frozenset[str]:
    """La visibilité de l'annotation d'une action d'insertion : une demande
    d'aparté (ou son annulation) ne concerne que le MJ et le demandeur
    (spec I.7) ; les autres sont perçues de tous ceux qui perçoivent
    l'événement."""
    if type in (AnnotationType.ASIDE_REQUEST, AnnotationType.ASIDE_REQUEST_CANCEL):
        return frozenset({transcript.game_master().id, author})
    return event.visibility
