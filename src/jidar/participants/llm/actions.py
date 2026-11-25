"""Les actions qu'un participant LLM peut choisir à une frontière (spec I.7,
III.4) : celles du catalogue, plus penser et arrêter de penser qui
n'existent que pour lui ; leurs libellés et l'état présent dit en clair
(forme `liste_etat`, conception 7.3).
"""

from enum import Enum

from jidar.protocol import Action
from jidar.transcript import (
    SILENCE_TICK_DURATION,
    EndCause,
    Event,
    EventType,
    Marker,
    ParticipantRole,
    TranscriptCore,
    display_name,
    format_seconds,
    is_word_boundary,
    silence_ticks,
)


class LlmAction(Enum):
    """Une réponse à la question `<agir>` ; les valeurs servent de clés aux
    libellés de la fiche (conception 7.5)."""

    NOTHING = "rien"
    TAKE_FLOOR = "parole"
    RAISE_HAND = "lever_main"
    LOWER_HAND = "baisser_main"
    START_SILENCE = "interrompre"
    THINK = "penser"
    STOP_THINKING = "arreter_penser"
    REQUEST_ASIDE = "aparte"
    CANCEL_ASIDE_REQUEST = "annuler_aparte"


#: Les actions transmises au moteur, et leur espèce du catalogue (spec I.7) ;
#: les autres sont internes au participant.
CATALOG: dict[LlmAction, Action] = {
    LlmAction.TAKE_FLOOR: Action.TAKE_FLOOR,
    LlmAction.RAISE_HAND: Action.RAISE_HAND,
    LlmAction.LOWER_HAND: Action.LOWER_HAND,
    LlmAction.START_SILENCE: Action.START_SILENCE,
    LlmAction.REQUEST_ASIDE: Action.REQUEST_ASIDE,
    LlmAction.CANCEL_ASIDE_REQUEST: Action.CANCEL_ASIDE_REQUEST,
}

_LABELS = {
    LlmAction.NOTHING: "Ne rien faire",
    LlmAction.TAKE_FLOOR: "Prendre la parole",
    LlmAction.RAISE_HAND: "Lever la main",
    LlmAction.LOWER_HAND: "Baisser la main",
    LlmAction.START_SILENCE: "T'interrompre (commencer un silence)",
    LlmAction.THINK: "Te mettre à réfléchir en silence",
    LlmAction.STOP_THINKING: "Arrêter de réfléchir",
    LlmAction.REQUEST_ASIDE: "Demander un aparté au MJ",
    LlmAction.CANCEL_ASIDE_REQUEST: "Annuler ta demande d'aparté",
}


def _asked_event(replica: TranscriptCore, marker: Marker) -> Event:
    """L'événement d'une frontière interrogée : une locution ou un silence, les
    seuls sur lesquels le moteur pose des lots (conception 4.3)."""
    event = replica.event(marker.event_index)
    if event.type not in (EventType.LOCUTION, EventType.SILENCE):
        raise ValueError(f"frontière {marker} sur un événement {event.type.value}")
    return event


def possible_actions(
    replica: TranscriptCore, me: str, marker: Marker, thinking: bool,
    inside_word: bool = False,
) -> list[LlmAction]:
    """Les actions envisageables par `me` à la frontière (spec I.7, III.4), « ne
    rien faire » en tête. Les actions discrètes (main, aparté) ne sont
    proposées qu'entre deux mots : de la locution en cours, ou de sa pensée
    (`inside_word` : la frontière tombe au milieu d'un mot de sa pensée). Le
    pilotage des apartés par le MJ n'est pas encore proposé."""
    event = _asked_event(replica, marker)
    state = replica.state_at(marker)
    hand = LlmAction.LOWER_HAND if me in state.hands_raised else LlmAction.RAISE_HAND
    aside = []
    if replica.participant(me).role is ParticipantRole.PLAYER:
        requested = me in state.aside_requests
        aside = [LlmAction.CANCEL_ASIDE_REQUEST if requested else LlmAction.REQUEST_ASIDE]
    if event.type is EventType.SILENCE:
        think = LlmAction.STOP_THINKING if thinking else LlmAction.THINK
        if inside_word:
            return [LlmAction.NOTHING, LlmAction.TAKE_FLOOR, think]
        return [LlmAction.NOTHING, LlmAction.TAKE_FLOOR, hand, think, *aside]
    if event.speaker == me:
        actions = [LlmAction.NOTHING, LlmAction.START_SILENCE]
    else:
        actions = [LlmAction.NOTHING, LlmAction.TAKE_FLOOR]
    if is_word_boundary(event, marker.boundary):
        actions += [hand, *aside]
    return actions


#: Forme `question` : chaque action est faite « immédiatement », et ne rien
#: faire dit ce qui dure (l'occasion d'agir revient au dixième suivant).
_QUESTION_LABELS = {
    LlmAction.TAKE_FLOOR: "Prendre la parole immédiatement",
    LlmAction.RAISE_HAND: "Lever la main immédiatement",
    LlmAction.LOWER_HAND: "Baisser la main immédiatement",
    LlmAction.START_SILENCE: "T'interrompre immédiatement (commencer un silence)",
    LlmAction.THINK: "Te mettre immédiatement à réfléchir en silence",
    LlmAction.STOP_THINKING: "Arrêter immédiatement de réfléchir",
    LlmAction.REQUEST_ASIDE: "Demander immédiatement un aparté au MJ",
    LlmAction.CANCEL_ASIDE_REQUEST: "Annuler immédiatement ta demande d'aparté",
}


def label(
    action: LlmAction,
    replica: TranscriptCore,
    me: str,
    marker: Marker,
    thinking: bool,
    overrides: dict[str, str],
    form: str = "liste_etat",
) -> str:
    """Le libellé d'une action dans la liste numérotée ; la fiche peut le
    remplacer (`overrides`, par valeur d'action)."""
    if action.value in overrides:
        return overrides[action.value]
    event = replica.event(marker.event_index)
    speaking = event.type is EventType.LOCUTION
    if form == "question":
        return _question_label(action, replica, me, event, thinking)
    if action is LlmAction.NOTHING:
        if speaking and event.speaker == me:
            return "Ne rien faire (continuer à parler)"
        if thinking:
            return "Ne rien faire (continuer à réfléchir)"
    if action is LlmAction.TAKE_FLOOR and speaking and event.speaker != me:
        return f"Prendre la parole (tu coupes {display_name(replica, event.speaker)})"
    return _LABELS[action]


def _question_label(
    action: LlmAction, replica: TranscriptCore, me: str, event: Event, thinking: bool
) -> str:
    speaking = event.type is EventType.LOCUTION
    other = display_name(replica, event.speaker) if speaking and event.speaker != me else None
    if action is LlmAction.NOTHING:
        if speaking and other is None:
            return "Ne rien faire (continuer à parler, au moins une syllabe de plus)"
        if other is not None:
            return f"Ne rien faire (écouter {other}, au moins une syllabe de plus)"
        if thinking:
            return "Ne rien faire (continuer à réfléchir, au moins 0,1 s de plus)"
        return "Ne rien faire (laisser durer le silence au moins 0,1 s de plus)"
    if action is LlmAction.TAKE_FLOOR and other is not None:
        return f"Prendre la parole immédiatement (tu coupes {other})"
    return _QUESTION_LABELS[action]


def situation(replica: TranscriptCore, me: str, marker: Marker, thinking: bool) -> str:
    """L'état présent dit en clair : qui parle, s'il vient de commencer (trois
    mots au plus) et s'il vient de couper le participant, et si c'est au milieu
    d'un mot ; ou depuis combien de temps dure le silence."""
    event = _asked_event(replica, marker)
    if event.type is EventType.SILENCE:
        seconds = format_seconds(silence_ticks(marker.boundary) * SILENCE_TICK_DURATION)
        text = f"silence depuis {seconds} s"
        return text + ", tu réfléchis" if thinking else text
    if event.speaker == me:
        text = "tu parles"
    else:
        name = display_name(replica, event.speaker)
        said = event.text[: event.cuts[marker.boundary - 1]] if marker.boundary else ""
        if len(said.split()) <= JUST_STARTED_WORDS:
            text = f"{name} vient de commencer à parler"
        else:
            text = f"{name} est en train de parler"
        if _cut_me(replica, me, marker.event_index, event.speaker):
            text += " et vient de te couper la parole"
    return text if is_word_boundary(event, marker.boundary) else text + ", au milieu d'un mot"


#: Jusqu'à ce nombre de mots, une locution « vient de commencer ».
JUST_STARTED_WORDS = 3


def _cut_me(replica: TranscriptCore, me: str, event_index: int, speaker: str) -> bool:
    """La locution précédente, perçue, était celle de `me`, coupée par `speaker`."""
    for index in range(event_index - 1, -1, -1):
        previous = replica.event(index)
        if previous.type is EventType.SKIP:
            continue
        return (previous.type is EventType.LOCUTION and previous.speaker == me
                and previous.end is not None and previous.end.cause is EndCause.TAKE_FLOOR
                and previous.end.author == speaker)
    return False
