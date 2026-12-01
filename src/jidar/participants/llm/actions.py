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

#: Les situations d'une action dans la question `<agir>` : les clés de ses
#: libellés (réglages de jeu, conception 7.5). « Ne rien
#: faire » se dit selon ce qui dure (parler, écouter, réfléchir, le silence),
#: prendre la parole selon qu'on coupe quelqu'un ou non, lever ou baisser la
#: main selon qu'on a la parole ou non ; `{autre}`, dans un libellé, est le
#: nom de celui qui parle.
LABEL_KEYS = (
    "rien_parle", "rien_ecoute", "rien_pense", "rien_silence",
    "parole_silence", "parole_coupe",
    "lever_main", "baisser_main", "lever_main_parle", "baisser_main_parle",
    "interrompre", "penser", "arreter_penser", "aparte", "annuler_aparte",
)
#: Les libellés où `{autre}` a un sens : quelqu'un d'autre parle.
OTHER_LABELS = ("rien_ecoute", "parole_coupe")
#: Les libellés des gestes de la main quand on a la parole, et celui des mêmes
#: gestes quand on ne l'a pas, dont ils partagent l'exposant (Benjamin, 1er
#: décembre : un libellé à part, l'exposant commun) ; et le libellé que prend
#: chacun dans des réglages d'avant, qui ne l'ont pas.
WHILE_SPEAKING = {"lever_main_parle": "lever_main", "baisser_main_parle": "baisser_main"}
#: Les situations des actions autres que « ne rien faire », clés des exposants.
EXPONENT_KEYS = tuple(key for key in LABEL_KEYS
                      if not key.startswith("rien_") and key not in WHILE_SPEAKING)

#: Les libellés de la forme `liste_etat`, avant les réglages de jeu.
LIST_LABELS = {
    "rien_parle": "Ne rien faire (continuer à parler)",
    "rien_ecoute": "Ne rien faire",
    "rien_pense": "Ne rien faire (continuer à réfléchir)",
    "rien_silence": "Ne rien faire",
    "parole_silence": "Prendre la parole",
    "parole_coupe": "Prendre la parole (tu coupes {autre})",
    "lever_main": "Lever la main",
    "baisser_main": "Baisser la main",
    "lever_main_parle": "Lever la main (tu as déjà la parole)",
    "baisser_main_parle": "Baisser la main (tu gardes la parole)",
    "interrompre": "T'interrompre (commencer un silence)",
    "penser": "Te mettre à réfléchir en silence",
    "arreter_penser": "Arrêter de réfléchir",
    "aparte": "Demander un aparté au MJ",
    "annuler_aparte": "Annuler ta demande d'aparté",
}

#: Les libellés de la forme `question` : chaque action est faite
#: « immédiatement », et ne rien faire dit ce qui dure (l'occasion d'agir
#: revient au dixième suivant).
QUESTION_LABELS = {
    "rien_parle": "Ne rien faire (continuer à parler, au moins une syllabe de plus)",
    "rien_ecoute": "Ne rien faire (écouter {autre}, au moins une syllabe de plus)",
    "rien_pense": "Ne rien faire (continuer à réfléchir, au moins 0,1 s de plus)",
    "rien_silence": "Ne rien faire (laisser durer le silence au moins 0,1 s de plus)",
    "parole_silence": "Prendre la parole immédiatement",
    "parole_coupe": "Prendre la parole immédiatement (tu coupes {autre})",
    "lever_main": "Lever la main immédiatement",
    "baisser_main": "Baisser la main immédiatement",
    "lever_main_parle": "Lever la main immédiatement (tu as déjà la parole)",
    "baisser_main_parle": "Baisser la main immédiatement (tu gardes la parole)",
    "interrompre": "T'interrompre immédiatement (commencer un silence)",
    "penser": "Te mettre immédiatement à réfléchir en silence",
    "arreter_penser": "Arrêter immédiatement de réfléchir",
    "aparte": "Demander immédiatement un aparté au MJ",
    "annuler_aparte": "Annuler immédiatement ta demande d'aparté",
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


def situation_key(
    action: LlmAction, replica: TranscriptCore, me: str, marker: Marker, thinking: bool
) -> str:
    """La situation d'une action à une frontière (`LABEL_KEYS`) : « ne rien
    faire » selon ce qui dure — sa propre parole, celle d'un autre, sa
    pensée, le silence —, prendre la parole selon qu'on coupe quelqu'un, lever
    ou baisser la main selon qu'on a la parole (`_parle`) ; les autres
    actions, leur nom."""
    event = replica.event(marker.event_index)
    other = event.type is EventType.LOCUTION and event.speaker != me
    match action:
        case LlmAction.NOTHING:
            if event.type is EventType.LOCUTION:
                return "rien_ecoute" if other else "rien_parle"
            return "rien_pense" if thinking else "rien_silence"
        case LlmAction.TAKE_FLOOR:
            return "parole_coupe" if other else "parole_silence"
        case LlmAction.RAISE_HAND | LlmAction.LOWER_HAND:
            speaking = event.type is EventType.LOCUTION and event.speaker == me
            return f"{action.value}_parle" if speaking else action.value
    return action.value


def exponent_key(
    action: LlmAction, replica: TranscriptCore, me: str, marker: Marker, thinking: bool
) -> str:
    """La clé de l'exposant d'une action à une frontière : celle de sa situation
    (`situation_key`), un geste de la main quand on a la parole prenant celui
    du même geste (`WHILE_SPEAKING`)."""
    key = situation_key(action, replica, me, marker, thinking)
    return WHILE_SPEAKING.get(key, key)


def complete_labels(labels: dict[str, str]) -> dict[str, str]:
    """Les libellés de réglages d'avant les gestes de la main quand on a la
    parole : ceux-ci, absents, prennent le libellé du même geste — la table
    joue comme avant. Rangés dans l'ordre de `LABEL_KEYS`, les clés inconnues
    à la fin (laissées à la vérification)."""
    merged = {**{key: labels[base] for key, base in WHILE_SPEAKING.items() if base in labels},
              **labels}
    return {**{key: merged[key] for key in LABEL_KEYS if key in merged}, **merged}


def label(
    action: LlmAction,
    replica: TranscriptCore,
    me: str,
    marker: Marker,
    thinking: bool,
    labels: dict[str, str],
) -> str:
    """Le libellé d'une action dans la liste numérotée : celui de sa situation
    (`situation_key`) dans les réglages, `{autre}` remplacé par le nom de
    celui qui parle."""
    text = labels[situation_key(action, replica, me, marker, thinking)]
    event = replica.event(marker.event_index)
    if event.type is EventType.LOCUTION and event.speaker != me:
        text = text.replace("{autre}", display_name(replica, event.speaker))
    return text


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
