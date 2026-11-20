"""L'exemple d'échange de la conception 3.7, joué par le moteur

Table : Alice (MJ) et Benjamin, humains ; Zorro, LLM. Silence par blocs de
10 ticks, lots de 5 ticks ; Zorro met 0,3 s à répondre. Le pilote en temps
virtuel joue la scène sans attente réelle : le déroulé est reproductible.

La démo affiche la chronologie de l'échange : ce que le moteur reçoit
(←) et ce qu'il envoie (→), daté en secondes virtuelles. Côté humains,
seuls les envois à Alice sont montrés (Benjamin reçoit les mêmes), et les
ticks de silence sont omis.

Déroulé (conception 3.7) :
1. ouverture : silence, demandes à Zorro lot par lot ;
2. Alice prend la parole au présent (0, 4) : troncature, demande annulée ;
3. Alice dit « Bonjour ! » ;
4. puis « Comment allez-vous ? », pendant la diffusion ;
5. Zorro lève la main après « Comment » : troncature, annotation, fin du
   texte d'Alice remise ;
6. Alice s'arrête : un silence ;
7. Zorro prend la parole dans le silence : génération de son segment ;
8. Benjamin lui coupe la parole.

Une demande annulée qui a déjà commencé ne peut pas être retirée de la
file de Zorro : sa réponse arrive quand même, et le moteur l'ignore.

Exécution : uv run python demos/demo_exchange.py
"""

import demo_helpers  # noqa: F401 — sortie UTF-8

from jidar.engine import (
    ApplyToSpeculative,
    Ask,
    AskAnswered,
    Cancel,
    Engine,
    EngineConfig,
    Generate,
    MessagesReceived,
    SegmentGenerated,
    SendToReactive,
    UniformArbitration,
    VirtualPilot,
)
from jidar.participants import (
    HumanScriptStep,
    ScriptedReactiveParticipant,
    ScriptedSpeculativeParticipant,
)
from jidar.protocol import (
    Action,
    EngineMessageType,
    Outcome,
    ParticipantAction,
    ParticipantMessage,
    ParticipantMessageType,
    ReactiveParticipantRelay,
    ReplicaOperation,
    ReplicaOperationKind,
    Reply,
)
from jidar.transcript import Marker, Participant, ParticipantRole, render_view

Op = ReplicaOperationKind

PEOPLE = [
    Participant("alice", "Alice", ParticipantRole.GAME_MASTER),
    Participant("benjamin", "Benjamin", ParticipantRole.PLAYER),
    Participant("zorro", "Zorro", ParticipantRole.PLAYER),
]
NAMES = {p.id: p.name for p in PEOPLE}


def act(kind: Action) -> ParticipantMessage:
    return ParticipantMessage(ParticipantMessageType.ACTION, ParticipantAction(kind))


def say(text: str) -> ParticipantMessage:
    return ParticipantMessage(ParticipantMessageType.LOCUTION, text)


def human(participant_id: str, *steps: tuple[int, int, ParticipantMessage]):
    script = [HumanScriptStep(Marker(i, b), message) for i, b, message in steps]
    return ScriptedReactiveParticipant(ReactiveParticipantRelay(), participant_id, PEOPLE, script)


def operation_text(operation: ReplicaOperation) -> str:
    match operation.kind, operation.data:
        case Op.ADD_SILENCE, (ticks, _):
            return f"ADD_SILENCE({ticks})"
        case Op.EXTEND_SILENCE, (ticks,):
            return f"EXTEND_SILENCE({ticks})"
        case Op.ADD_LOCUTION, (speaker, text, _, _):
            return f"ADD_LOCUTION {NAMES[speaker]} « {text} »"
        case Op.EXTEND_LOCUTION, (text, _):
            return f"EXTEND_LOCUTION « {text} »"
        case Op.ADD_ANNOTATION, (annotation_type, author, *_):
            return f"ADD_ANNOTATION {annotation_type.value} {NAMES[author]}"
        case Op.END_EVENT, (cause, author):
            return f"END_EVENT {cause.value} {NAMES[author]}"
        case Op.TRUNCATE, (Marker(event_index, boundary),):
            return f"TRUNCATE(({event_index}, {boundary}))"
        case kind, _:
            return kind.name


def message_text(message: ParticipantMessage) -> str:
    if message.type is ParticipantMessageType.LOCUTION:
        return f"n° {message.seq} LOCUTION « {message.data} »"
    return f"n° {message.seq} {message.data.kind.value}"


def reply_text(reply: Reply) -> str:
    """Une réponse à une requête (spec II.5)."""
    match reply.outcome:
        case Outcome.ACCEPTED:
            return f"n° {reply.request} recevable"
        case Outcome.REJECTED:
            return f"n° {reply.request} irrecevable ({reply.reason.value})"
    ticks = reply.completion.ticks
    done = f" : {ticks.diffused} ticks diffusés sur {ticks.total}" if ticks else ""
    return f"n° {reply.request} achevée, {reply.completion.result.value}{done}"


def line(signal) -> str | None:
    """Une ligne de la chronologie, ou rien pour ce qu'on omet."""
    match signal:
        case MessagesReceived(messages):
            return "\n".join(
                f"← {NAMES[pid]:<8} {message_text(message)}" for pid, message in messages
            )
        case AskAnswered(request_id, actions):
            answer = ", ".join(f"{a.kind.value} à {a.boundary}" for a in actions) or "ne pas agir"
            return f"← Zorro    réponse n° {request_id} : {answer}"
        case SegmentGenerated(request_id, segment):
            final = " (dernier)" if segment.final else ""
            return f"← Zorro    segment n° {request_id} : « {segment.text} »{final}"
        case ApplyToSpeculative(pid, operation):
            return f"→ {NAMES[pid]:<8} {operation_text(operation)}"
        case Ask(request_id, pid, event_index, start, end):
            return f"→ {NAMES[pid]:<8} n° {request_id} ask({event_index}, {start}, {end})"
        case Generate(request_id, pid):
            return f"→ {NAMES[pid]:<8} n° {request_id} generate()"
        case Cancel(request_id):
            return f"→ (pilote) annule la demande n° {request_id}"
        case SendToReactive(pid, message) if message.type is EngineMessageType.REPLY:
            return f"→ {NAMES[pid]:<8} {reply_text(message.data)}"
        case SendToReactive("alice", message) if message.type is EngineMessageType.OPERATION:
            if message.data.kind is Op.EXTEND_SILENCE:
                return None
            return f"→ Alice    {operation_text(message.data)}"
    return None


def main() -> None:
    alice = human(
        "alice",
        (0, 4, act(Action.TAKE_FLOOR)),
        (0, 4, say("Bonjour !")),
        (1, 2, say(" Comment allez-vous ?")),
        (1, 3, act(Action.STOP_SPEAKING)),
    )
    benjamin = human(
        "benjamin",
        (3, 3, act(Action.TAKE_FLOOR)),
        (3, 3, say("Enchanté.")),
    )
    zorro = ScriptedSpeculativeParticipant(
        "zorro",
        PEOPLE,
        segments=[("Je m'appelle Zorro.", True)],
        actions=[(1, 7, Action.RAISE_HAND, {}), (2, 5, Action.TAKE_FLOOR, {})],
    )
    engine = Engine(
        PEOPLE,
        reactive_ids=["alice", "benjamin"],
        speculative_ids=["zorro"],
        config=EngineConfig(silence_block=10, lot_size=5),
        arbitration=UniformArbitration(0),
    )
    pilot = VirtualPilot(
        engine,
        reactive={"alice": alice, "benjamin": benjamin},
        speculative={"zorro": zorro},
        latencies={"zorro": 0.3},
    )
    pilot.run(until=3.5)

    print("Chronologie (secondes virtuelles) :\n")
    for t, signal in pilot.log:
        text = line(signal)
        if text:
            for part in text.split("\n"):
                print(f"{t:5.1f}  {part}")
    print("\nLa vue d'Alice à t = 3,5 s :\n")
    print(render_view(alice.replica, "alice"))


if __name__ == "__main__":
    main()
