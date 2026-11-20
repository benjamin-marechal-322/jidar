"""Outils des tests du moteur : une table de jeu en temps virtuel, avec des
participants scriptés. Par convention, Alice (MJ), Benjamin et Charlie sont
humains ; Yoko et Zorro sont des LLM."""

from jidar.engine import Engine, EngineConfig, UniformArbitration, VirtualPilot
from jidar.participants import (
    HumanScriptStep,
    ScriptedReactiveParticipant,
    ScriptedSpeculativeParticipant,
)
from jidar.protocol import (
    Action,
    ParticipantAction,
    ParticipantMessage,
    ParticipantMessageType,
    ReactiveParticipantRelay,
    ReplicaOperationKind,
)
from jidar.transcript import EventType, Marker, Participant, ParticipantRole

Op = ReplicaOperationKind

PEOPLE = [
    Participant("alice", "Alice", ParticipantRole.GAME_MASTER),
    Participant("benjamin", "Benjamin", ParticipantRole.PLAYER),
    Participant("charlie", "Charlie", ParticipantRole.PLAYER),
    Participant("zorro", "Zorro", ParticipantRole.PLAYER),
    Participant("yoko", "Yoko", ParticipantRole.PLAYER),
]
EVERYONE = frozenset(p.id for p in PEOPLE)

#: Une locution de 10 ticks ; frontières entre mots : 3, 6, 9 et 10.
GREETING = "Bonjour, comment allez-vous ?"  # B|onj|our,| c|omm|ent| all|ez-v|ous| ?


def act(kind: Action, **payload) -> ParticipantMessage:
    return ParticipantMessage(ParticipantMessageType.ACTION, ParticipantAction(kind, payload))


def say(text: str) -> ParticipantMessage:
    return ParticipantMessage(ParticipantMessageType.LOCUTION, text)


def at(event_index: int, boundary: int, message: ParticipantMessage) -> HumanScriptStep:
    """L'étape « envoyer `message` dès que la copie couvre (événement,
    frontière) »."""
    return HumanScriptStep(Marker(event_index, boundary), message)


def human(participant_id: str, *steps: HumanScriptStep) -> ScriptedReactiveParticipant:
    return ScriptedReactiveParticipant(ReactiveParticipantRelay(), participant_id, PEOPLE, steps)


def llm(participant_id: str, segments=(), actions=()) -> ScriptedSpeculativeParticipant:
    return ScriptedSpeculativeParticipant(
        participant_id, PEOPLE, segments=list(segments), actions=list(actions)
    )


def table(
    humans=(),
    llms=(),
    latencies=None,
    seed=0,
    silence_block=10,
    lot_size=5,
    arbitration=None,
    anticipation=None,
    parallel=False,
    number_converter=None,
):
    """Un moteur et son pilote en temps virtuel, avec ces participants."""
    engine = Engine(
        PEOPLE,
        reactive_ids=[h.participant_id for h in humans],
        speculative_ids=[m.participant_id for m in llms],
        config=EngineConfig(silence_block=silence_block, lot_size=lot_size),
        arbitration=arbitration or UniformArbitration(seed),
        anticipation=anticipation,
        number_converter=number_converter,
    )
    pilot = VirtualPilot(
        engine,
        reactive={h.participant_id: h for h in humans},
        speculative={m.participant_id: m for m in llms},
        latencies=latencies,
        parallel=parallel,
    )
    return engine, pilot


def shape(transcript) -> list[tuple]:
    """Le transcript en bref : (type, locuteur, texte) pour une locution,
    (type, durée) sinon."""
    result = []
    for event in transcript.events:
        if event.type is EventType.LOCUTION:
            result.append(("locution", event.speaker, event.text))
        else:
            result.append((event.type.value, event.duration_ticks))
    return result


def annotations(event) -> list[tuple]:
    """Les annotations d'un événement : (frontière, type, auteur)."""
    return [
        (tick + 1, annotation.type, annotation.author)
        for tick, items in event.annotations.items()
        for annotation in items
    ]


def kinds(participant) -> list[Op]:
    """Les espèces des opérations reçues par un participant, dans l'ordre."""
    return [operation.kind for operation in participant.received]


def outcomes(participant) -> list[tuple]:
    """Les réponses reçues par un participant réactif : (n° de requête,
    issue, raison d'un refus ou résultat d'un achèvement)."""
    result = []
    for reply in participant.replies:
        detail = reply.reason or (reply.completion.result if reply.completion else None)
        result.append((reply.request, reply.outcome, detail))
    return result


def rejections(participant) -> list:
    """Les raisons des refus reçus par un participant réactif, dans l'ordre."""
    return [reply.reason for reply in participant.replies if reply.reason is not None]
