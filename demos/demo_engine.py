"""Le moteur en temps réel (conception 4) : une scène jouée à la table

Table : Alice (MJ, humaine), Benjamin et Charlie (joueurs humains), Zorro
(joueur LLM). Les humains et Zorro sont scriptés ; Zorro met 0,3 s à
répondre à chaque demande. Le pilote temps réel exécute les ordres du
moteur avec de vraies attentes : la scène se déroule au rythme de la
diffusion, un tick de silence toutes les 0,1 s.

On la suit par les yeux de Charlie, qui ne fait que regarder : chaque
opération que le moteur lui diffuse est affichée à son arrivée — les
ticks des locutions, les points du silence (un par tick), les
annotations, les événements d'aparté. À la fin, la vue complète de
Charlie (spec I.1).

Déroulé :
- Alice prend la parole et accueille les joueurs ;
- Benjamin lève la main au milieu d'un mot : sa main est inscrite à la
  fin du mot (spec II.1) ;
- Zorro prend la parole dans le silence qui suit — décidé par
  anticipation, pendant que les humains entendaient encore Alice ;
- Benjamin prend la parole après Zorro, puis baisse la main ;
- Alice prend Zorro en aparté : Charlie, absent, voit l'aparté commencer
  puis finir, sans rien en entendre (spec I.8).

Exécution : uv run python demos/demo_engine.py
"""

import threading
import time

import demo_helpers  # noqa: F401 — sortie UTF-8

from jidar.engine import Engine, EngineConfig, RealTimePilot, UniformArbitration
from jidar.participant import ParticipantAction, ParticipantActionKind
from jidar.participant.operation import ReplicaOperationKind, apply_to_core
from jidar.participant.reactive import (
    HumanScriptStep,
    ParticipantMessage,
    ParticipantMessageType,
    ReactiveParticipantRelay,
    ScriptedReactiveParticipant,
)
from jidar.participant.speculative import ScriptedSpeculativeParticipant
from jidar.transcript import (
    AnnotationType,
    Marker,
    Participant,
    ParticipantRole,
    TextFormat,
    TranscriptCore,
    display_name,
    render_view,
)

Action = ParticipantActionKind
Op = ReplicaOperationKind

PEOPLE = [
    Participant("alice", "Alice", ParticipantRole.GAME_MASTER),
    Participant("benjamin", "Benjamin", ParticipantRole.PLAYER),
    Participant("charlie", "Charlie", ParticipantRole.PLAYER),
    Participant("zorro", "Zorro", ParticipantRole.PLAYER),
]

WELCOME = "Bienvenue à la taverne du Dragon borgne. Que faites-vous ?"
ZORRO_SAYS = "Je commande une bière, et j'observe la salle."
BENJAMIN_SAYS = "Moi, je m'approche du comptoir."
ALICE_WHISPERS = "Zorro, un homme encapuchonné te fixe."


def act(kind: Action, payload: dict | None = None) -> ParticipantMessage:
    action = ParticipantAction(kind, payload or {})
    return ParticipantMessage(ParticipantMessageType.ACTION, action)


def say(text: str) -> ParticipantMessage:
    return ParticipantMessage(ParticipantMessageType.LOCUTION, text)


def human(participant_id: str, *steps: tuple[int, int, ParticipantMessage]):
    script = [HumanScriptStep(Marker(i, b), message) for i, b, message in steps]
    return ScriptedReactiveParticipant(ReactiveParticipantRelay(), participant_id, PEOPLE, script)


class Pondering:
    """Un participant spéculatif qui met `latency` secondes à répondre."""

    def __init__(self, participant: ScriptedSpeculativeParticipant, latency: float):
        self.participant_id = participant.participant_id
        self._participant = participant
        self._latency = latency

    def apply(self, operation):
        self._participant.apply(operation)

    def ask(self, event_index, start, end, request_id=None):
        time.sleep(self._latency)
        return self._participant.ask(event_index, start, end, request_id=request_id)

    def generate(self, request_id=None):
        time.sleep(self._latency)
        return self._participant.generate(request_id=request_id)

    def cancel(self, request_id):
        self._participant.cancel(request_id)


class Spectator:
    """Charlie : il regarde, et affiche chaque opération à son arrivée."""

    def __init__(self):
        self.relay = ReactiveParticipantRelay()
        self.replica = TranscriptCore(PEOPLE)
        self._format = TextFormat()

    def run(self, stop: threading.Event) -> None:
        while not stop.is_set():
            if self.relay.wait_engine_message(0.05):
                for message in self.relay.get_engine_messages():
                    self._show(message.data)

    def _name(self, participant_id: str) -> str:
        return display_name(self.replica, participant_id)

    def _show(self, operation) -> None:
        apply_to_core(self.replica, operation)
        name = self._name
        match operation.kind, operation.data:
            case Op.ADD_LOCUTION, (speaker, text, _, _):
                print(f"\n{name(speaker)} : {text}", end="")
            case Op.EXTEND_LOCUTION, (text, _):
                print(text, end="")
            case Op.ADD_SILENCE, _:
                print("\n  ·", end="")
            case Op.EXTEND_SILENCE, _:
                print("·", end="")
            case Op.ADD_EVENT, _:  # un événement d'aparté : son rendu
                print("\n" + render_view(self.replica, "charlie").split("\n")[-1], end="")
            case Op.ADD_ANNOTATION, (AnnotationType.HAND_RAISE, author, *_):
                print(" " + self._format.hand_raise.format(name=name(author)), end="")
            case Op.ADD_ANNOTATION, (AnnotationType.HAND_LOWER, author, *_):
                print(" " + self._format.hand_lower.format(name=name(author)), end="")
        print(end="", flush=True)


def main() -> None:
    # événements : 0 silence, 1 Alice, 2 silence, 3 Zorro, 4 silence,
    # 5 Benjamin, 6 silence, 7 début d'aparté, 8 silence, 9 Alice, 10 silence,
    # 11 fin d'aparté
    alice = human(
        "alice",
        (0, 4, act(Action.TAKE_FLOOR)),
        (0, 4, say(WELCOME)),
        (1, 1, act(Action.STOP_SPEAKING)),  # la locution finit à la fin du texte transmis
        (6, 4, act(Action.ASIDE_START, {"participants": ["alice", "zorro"]})),
        (8, 3, act(Action.TAKE_FLOOR)),
        (8, 3, say(ALICE_WHISPERS)),
        (9, 1, act(Action.STOP_SPEAKING)),
        (10, 4, act(Action.ASIDE_END)),
    )
    benjamin = human(
        "benjamin",
        (1, 9, act(Action.RAISE_HAND)),  # au milieu de « taverne »
        (4, 6, act(Action.TAKE_FLOOR)),
        (4, 6, say(BENJAMIN_SAYS)),
        (5, 3, act(Action.LOWER_HAND)),
        (5, 4, act(Action.STOP_SPEAKING)),
    )
    zorro = ScriptedSpeculativeParticipant(
        "zorro", PEOPLE, segments=[(ZORRO_SAYS, True)], actions=[(2, 5, Action.TAKE_FLOOR, {})]
    )
    charlie = Spectator()
    humans = {"alice": alice, "benjamin": benjamin, "charlie": charlie}

    engine = Engine(
        PEOPLE,
        reactive_ids=list(humans),
        speculative_ids=["zorro"],
        config=EngineConfig(silence_block=10, lot_size=5),
        arbitration=UniformArbitration(0),
    )
    pilot = RealTimePilot(
        engine,
        relays={pid: participant.relay for pid, participant in humans.items()},
        speculative={"zorro": Pondering(zorro, latency=0.3)},
    )
    stop = threading.Event()
    threads = [threading.Thread(target=p.run, args=(stop,)) for p in humans.values()]
    for thread in threads:
        thread.start()
    print("La scène, vue par Charlie (un point par tick de silence) :")
    try:
        pilot.run(duration=14.0)
    finally:
        stop.set()
        for thread in threads:
            thread.join()
    print("\n\nLa vue de Charlie à la fin (spec I.1) :\n")
    print(render_view(charlie.replica, "charlie"))


if __name__ == "__main__":
    main()
