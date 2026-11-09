"""Le moteur en temps réel (conception 4) : une scène jouée à la table

Table : Alice (MJ, humaine), Benjamin et Charlie (joueurs humains), Zorro
(joueur LLM). Les humains et Zorro sont scriptés ; Zorro met 0,3 s à
répondre à chaque demande. Le pilote temps réel exécute les ordres du
moteur avec de vraies attentes : la scène se déroule au rythme de la
diffusion, un tick de silence toutes les 0,1 s.

On la suit par les yeux de Charlie, qui ne fait que regarder : chaque
opération que le moteur lui diffuse est affichée à son arrivée — les
ticks des locutions, les points du silence (un par tick), les
annotations. À la fin, la vue complète de Charlie (spec I.1).

Déroulé :
- Alice prend la parole et accueille les joueurs ;
- Benjamin lève la main au milieu d'un mot : sa main est inscrite à la
  fin du mot (spec II.1) ;
- Zorro prend la parole dans le silence qui suit — décidé par
  anticipation, pendant que les humains entendaient encore Alice ;
- Benjamin prend la parole après Zorro, puis baisse la main.

Exécution : uv run python demos/demo_engine.py
"""

import threading
import time

import demo_helpers  # noqa: F401 — sortie UTF-8

from jidar.engine import Engine, EngineConfig, UniformArbitration
from jidar.engine.realtime_pilot import RealTimePilot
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


def act(kind: Action) -> ParticipantMessage:
    return ParticipantMessage(ParticipantMessageType.ACTION, ParticipantAction(kind))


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

    def ask(self, event_index, start, end):
        time.sleep(self._latency)
        return self._participant.ask(event_index, start, end)

    def generate(self):
        time.sleep(self._latency)
        return self._participant.generate()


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

    def _show(self, operation) -> None:
        apply_to_core(self.replica, operation)
        kind, data = operation.kind, operation.data
        if kind is Op.ADD_LOCUTION:
            print(f"\n{display_name(self.replica, data[0])} : {data[1]}", end="")
        elif kind is Op.EXTEND_LOCUTION:
            print(data[0], end="")
        elif kind is Op.ADD_SILENCE:
            print("\n  ·", end="")
        elif kind is Op.EXTEND_SILENCE:
            print("·", end="")
        elif kind is Op.ADD_ANNOTATION:
            # la démo ne fait que lever et baisser la main
            template = {
                AnnotationType.HAND_RAISE: self._format.hand_raise,
                AnnotationType.HAND_LOWER: self._format.hand_lower,
            }[data[0]]
            print(" " + template.format(name=display_name(self.replica, data[1])), end="")
        print(end="", flush=True)


def main() -> None:
    # événements : 0 silence, 1 Alice, 2 silence, 3 Zorro, 4 silence, 5 Benjamin
    alice = human(
        "alice",
        (0, 4, act(Action.TAKE_FLOOR)),
        (0, 4, say(WELCOME)),
        (1, 1, act(Action.STOP_SPEAKING)),  # la locution finit à la fin du texte transmis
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
        pilot.run(duration=9.0)
    finally:
        stop.set()
        for thread in threads:
            thread.join()
    print("\n\nLa vue de Charlie à la fin (spec I.1) :\n")
    print(render_view(charlie.replica, "charlie"))


if __name__ == "__main__":
    main()
