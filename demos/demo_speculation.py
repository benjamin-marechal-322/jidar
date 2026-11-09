"""Le futur anticipé : ce que détient chaque participant (spec I.3, III.1 à III.3)

Table : Alice (MJ) et Benjamin, humains ; Zorro et Yoko, LLM. Le moteur
joue la scène en temps virtuel ; la démo l'arrête à trois instants et
montre la vue de chaque participant — le rendu de sa copie du transcript
(spec I.1, conception 2.7) :

- les humains reçoivent le transcript tick par tick, au rythme du présent :
  jamais de contenu au-delà, jamais de troncature (spec I.3) ;
- les LLM reçoivent le contenu dès qu'il est produit, futur anticipé
  compris, et les troncatures quand un pari est raté (spec III.3).

Déroulé : Alice propose d'aller au marché ; Yoko prend la parole dans le
silence qui suit. Le moteur parie qu'aucun humain n'agira : il anticipe la
locution de Yoko et le silence qui la suit, où Zorro lèverait la main.
Mais Benjamin lève la main pendant le mot « idée » : sa main est
inscrite à la fin du mot (spec II.1), tout ce qui suivait est jeté — la
main anticipée de Zorro comprise —, et Yoko régénère la suite de sa
locution, la main de Benjamin désormais dans son contexte (spec III.1).

Exécution : uv run python demos/demo_speculation.py
"""

import textwrap

import demo_helpers  # noqa: F401 — sortie UTF-8

from jidar.engine import Engine, EngineConfig, UniformArbitration, VirtualPilot
from jidar.participant import ParticipantAction, ParticipantActionKind
from jidar.participant.reactive import (
    HumanScriptStep,
    ParticipantMessage,
    ParticipantMessageType,
    ReactiveParticipantRelay,
    ScriptedReactiveParticipant,
)
from jidar.participant.speculative import ScriptedSpeculativeParticipant
from jidar.transcript import Marker, Participant, ParticipantRole, render_view

Action = ParticipantActionKind

PEOPLE = [
    Participant("alice", "Alice", ParticipantRole.GAME_MASTER),
    Participant("benjamin", "Benjamin", ParticipantRole.PLAYER),
    Participant("zorro", "Zorro", ParticipantRole.PLAYER),
    Participant("yoko", "Yoko", ParticipantRole.PLAYER),
]


def act(kind: Action) -> ParticipantMessage:
    return ParticipantMessage(ParticipantMessageType.ACTION, ParticipantAction(kind))


def say(text: str) -> ParticipantMessage:
    return ParticipantMessage(ParticipantMessageType.LOCUTION, text)


def human(participant_id: str, *steps: tuple[int, int, ParticipantMessage]):
    script = [HumanScriptStep(Marker(i, b), message) for i, b, message in steps]
    return ScriptedReactiveParticipant(ReactiveParticipantRelay(), participant_id, PEOPLE, script)


def perspectives(title: str, now: float, engine: Engine, humans, llms) -> None:
    """La vue des humains et celle des LLM à cet instant : au sein d'une
    même voie, tous détiennent la même chose."""
    present = engine.transcript.present
    print(f"\n— {title} (t = {now:.2f} s, présent ({present.event_index}, {present.boundary}))")
    for lane, participants in (("humains", humans), ("LLM", llms)):
        views = {render_view(p.replica, p.participant_id) for p in participants}
        assert len(views) == 1, "une même voie, une même vue"
        names = ", ".join(p.participant_id.capitalize() for p in participants)
        print(f"  {names} ({lane}) :")
        print(textwrap.indent(views.pop(), "    "))


def main() -> None:
    # événements : 0 silence, 1 Alice, 2 silence, 3 Yoko, 4 silence
    alice = human(
        "alice",
        (0, 3, act(Action.TAKE_FLOOR)),
        (0, 3, say("Allons au marché.")),
        (1, 1, act(Action.STOP_SPEAKING)),
    )
    benjamin = human("benjamin", (3, 3, act(Action.RAISE_HAND)))  # pendant « idée »
    yoko = ScriptedSpeculativeParticipant(
        "yoko",
        PEOPLE,
        segments=[
            ("Bonne idée, allons-y tous ensemble.", True),
            (" Benjamin, tu voulais dire quelque chose ?", True),  # la suite régénérée
        ],
        actions=[(2, 3, Action.TAKE_FLOOR, {})],
    )
    zorro = ScriptedSpeculativeParticipant(
        "zorro", PEOPLE, actions=[(4, 5, Action.RAISE_HAND, {})]
    )
    engine = Engine(
        PEOPLE,
        reactive_ids=["alice", "benjamin"],
        speculative_ids=["zorro", "yoko"],
        config=EngineConfig(silence_block=10, lot_size=5),
        arbitration=UniformArbitration(0),
    )
    pilot = VirtualPilot(
        engine,
        reactive={"alice": alice, "benjamin": benjamin},
        speculative={"zorro": zorro, "yoko": yoko},
    )
    humans, llms = (alice, benjamin), (zorro, yoko)

    pilot.run(until=1.35)
    perspectives(
        "Le pari : les LLM détiennent le futur anticipé, les humains ont entendu « Bonne »",
        pilot.now,
        engine,
        humans,
        llms,
    )
    pilot.run(until=1.45)
    perspectives(
        "Le pari est raté : Benjamin lève la main, inscrite à la fin du mot ; la suite "
        "anticipée est jetée, la main de Zorro comprise, et Yoko régénère la sienne",
        pilot.now,
        engine,
        humans,
        llms,
    )
    pilot.run(until=4.0)
    perspectives(
        "Les humains ont tout entendu : les vues convergent",
        pilot.now,
        engine,
        humans,
        llms,
    )


if __name__ == "__main__":
    main()
