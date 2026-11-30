"""Une table entièrement LLM, jouée en temps virtuel (conception 9.1) : Vera
mène, d'un à quatre joueurs parmi Yoko, Zorro, Xéna et Walter jouent, sur un
scénario que le MJ seul connaît. Pour la démo et l'optimisation des
réglages de jeu : une partie d'une durée de jeu donnée, bornée en temps
réel, enregistrée au besoin, et sa vue d'ensemble, pensées comprises."""

import random
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jidar.engine import Engine, EngineConfig, UniformArbitration, VirtualPilot
from jidar.inference import InferenceService
from jidar.participants.llm import (
    LlmParticipant,
    ModelSheet,
    game_master_profile,
    profile_text,
)
from jidar.recording import GameRecorder
from jidar.transcript import Participant, ParticipantRole, ThoughtNote, render_overview

#: La table entièrement LLM au complet : Vera, MJ, et quatre joueurs.
LLM_TABLE = [
    Participant("vera", "Vera", ParticipantRole.GAME_MASTER),
    Participant("yoko", "Yoko", ParticipantRole.PLAYER),
    Participant("zorro", "Zorro", ParticipantRole.PLAYER),
    Participant("xena", "Xéna", ParticipantRole.PLAYER),
    Participant("walter", "Walter", ParticipantRole.PLAYER),
]

#: Les joueurs de la table, par nom.
PLAYERS = [p.name for p in LLM_TABLE if p.role is ParticipantRole.PLAYER]
#: Le pas de jeu entre deux appels de `on_step`, en secondes.
STEP = 0.5


def seated(players: Sequence[str] | None = None) -> list[Participant]:
    """Les participants d'une table : Vera et les joueurs nommés (tous si
    None), dans l'ordre de la table au complet ; `ValueError` si un nom est
    inconnu ou répété, ou s'il n'y a aucun joueur."""
    if players is None:
        return list(LLM_TABLE)
    unknown = [name for name in players if name not in PLAYERS]
    if unknown or not players or len(set(players)) != len(players):
        raise ValueError(f"joueurs invalides : {list(players)} (parmi {PLAYERS}, sans "
                         f"répétition, au moins un)")
    return [p for p in LLM_TABLE
            if p.role is ParticipantRole.GAME_MASTER or p.name in players]


@dataclass
class TableGame:
    """Une partie jouée : le moteur et les participants à la fin, la durée de
    jeu atteinte et le temps réel passé à jouer (sans l'écriture de
    l'enregistrement), et si la borne en temps réel l'a arrêtée avant la
    durée demandée (`stopped`)."""

    engine: Engine
    llms: dict[str, LlmParticipant]
    game_seconds: float
    wall_seconds: float
    stopped: bool
    recording: Path | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    def overview(self) -> str:
        """La vue d'ensemble de la partie, pensées comprises (conception 2.9)."""
        return render_overview(self.engine.transcript, thoughts=thought_notes(self.llms))


def thought_notes(llms: Mapping[str, LlmParticipant]) -> dict[int, list[ThoughtNote]]:
    """Les pensées des LLM, pour la vue d'ensemble, par index du silence où
    elles ont lieu (la copie d'un participant a les index du transcript,
    conception 2.7), tick par tick."""
    notes: dict[int, list[ThoughtNote]] = {}
    for pid, participant in llms.items():
        for thought in participant.thoughts:
            notes.setdefault(thought.event_index, []).append(
                ThoughtNote(pid, thought.start, tuple(participant.thought_ticks(thought)),
                            thought.closed))
    return notes


def table_participants(
    service: InferenceService, sheet: ModelSheet, scenario: Path, seed: int,
    people: list[Participant] = LLM_TABLE,
) -> dict[str, LlmParticipant]:
    """Les participants LLM de la table : leurs profils (ceux des réglages),
    le scénario dans les notes du MJ, un tirage au hasard propre à chacun,
    issu de la graine."""
    rng = random.Random(seed)
    llms = {}
    for person in people:
        if person.role is ParticipantRole.GAME_MASTER:
            profile = game_master_profile(person.name, scenario, sheet.profiles)
        else:
            profile = profile_text(person.name, sheet.profiles)
        llms[person.id] = LlmParticipant(person.id, people, service, sheet, profile,
                                         rng=random.Random(rng.random()))
    return llms


def play_table(
    service: InferenceService,
    sheet: ModelSheet,
    scenario: Path,
    duration: float,
    seed: int = 1,
    wall_limit: float | None = None,
    recording: Path | None = None,
    meta: Mapping[str, Any] | None = None,
    clock: Callable[[], float] = time.monotonic,
    on_step: Callable[[float, float], None] | None = None,
    players: Sequence[str] | None = None,
) -> TableGame:
    """Joue une partie de `duration` secondes de jeu, en temps virtuel (les
    LLM interrogés en parallèle), avec Vera et les joueurs nommés (tous si
    None). Arrêtée plus tôt si elle dépasse `wall_limit` secondes de temps
    réel — contrôlé avant chaque événement du pilote ; la durée de jeu
    atteinte est alors celle du dernier événement traité. Enregistrée dans
    `recording` s'il est donné (conception 8), avec `meta` ; l'écriture de
    l'enregistrement ne compte pas dans le temps réel. `on_step(jeu, réel)`
    est appelée tous les `STEP` secondes de jeu."""
    people = seated(players)
    llms = table_participants(service, sheet, scenario, seed, people)
    engine = Engine(
        people,
        reactive_ids=[],
        speculative_ids=list(llms),
        config=EngineConfig(silence_block=10, lot_size=5),
        arbitration=UniformArbitration(seed),
    )
    record = dict(meta or {}) | {"scenario": scenario.name, "graine": seed,
                                 "joueurs": [p.name for p in people
                                             if p.role is ParticipantRole.PLAYER],
                                 "duree": duration, "modele": sheet.model,
                                 "reglages": sheet.game_settings()}
    recorder = GameRecorder(engine, service, llms, record) if recording else None
    pilot = VirtualPilot(engine, speculative=recorder.wrap() if recorder else llms,
                         parallel=True)
    started = clock()

    def over() -> bool:
        return wall_limit is not None and clock() - started > wall_limit

    until, stopped = 0.0, False
    try:
        while until < duration and not stopped:
            target = min(until + STEP, duration)
            stopped = not pilot.run(until=target, stop=over)
            until = pilot.now if stopped else target
            if on_step is not None:
                on_step(until, clock() - started)
        wall = clock() - started
    finally:
        if recorder is not None:
            recorder.meta |= {"arretee": stopped, "duree_atteinte": until}
            recorder.write(recording)
            recorder.close()
    return TableGame(engine, llms, until, wall, stopped, recording, record)
