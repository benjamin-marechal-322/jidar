"""L'évaluation d'un candidat (conception 9) : une partie par scénario, sur
la table LLM, d'une durée de jeu fixée et bornée en temps réel, enregistrée,
puis jugée ; et les notes qui en découlent."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from statistics import mean
from typing import Any

from jidar.inference import InferenceService
from jidar.participants.llm import ModelSheet
from jidar.participants.llm.sheet import scenario_text
from jidar.table import play_table

from .juge import Verdict, judge
from .selection import axis_scores, criterion_means


@dataclass
class GameResult:
    """Une partie jouée et jugée : son scénario (le nom du fichier), sa
    graine, la durée de jeu atteinte, le temps réel passé, si elle a été
    arrêtée faute de temps réel, et le jugement."""

    scenario: str
    seed: int
    game_seconds: float
    wall_seconds: float
    stopped: bool
    verdict: Verdict

    def to_json(self) -> dict[str, Any]:
        return {"scenario": self.scenario, "graine": self.seed, "jeu": self.game_seconds,
                "reel": self.wall_seconds, "arretee": self.stopped,
                "verdict": self.verdict.to_json()}

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> "GameResult":
        return cls(data["scenario"], data["graine"], data["jeu"], data["reel"],
                   data["arretee"], Verdict.from_json(data["verdict"]))


@dataclass
class Evaluation:
    """Les parties d'un candidat, et ses notes : les parties non jugées (le
    juge n'a pas rendu de jugement lisible) n'y comptent pas."""

    games: list[GameResult] = field(default_factory=list)

    def judged(self) -> list[GameResult]:
        return [game for game in self.games if not game.verdict.error]

    def means(self) -> dict[str, float | None]:
        return criterion_means(game.verdict.scores for game in self.judged())

    def axes(self) -> dict[str, float | None]:
        return axis_scores(self.means())

    def overall(self) -> float | None:
        values = [g.verdict.overall for g in self.judged() if g.verdict.overall is not None]
        return mean(values) if values else None

    def to_json(self) -> list[dict[str, Any]]:
        return [game.to_json() for game in self.games]

    @classmethod
    def from_json(cls, data: list[Mapping[str, Any]]) -> "Evaluation":
        return cls([GameResult.from_json(item) for item in data])


def play_and_judge(
    service: InferenceService,
    sheet: ModelSheet,
    scenario: Path,
    seed: int,
    duration: float,
    wall_limit: float,
    ask: Callable[[str, str], str],
    recording: Path | None = None,
    meta: Mapping[str, Any] | None = None,
) -> GameResult:
    """Joue une partie du candidat chargé dans `sheet` et la fait juger ;
    `ask(système, utilisateur)` interroge le juge."""
    game = play_table(service, sheet, scenario, duration, seed=seed, wall_limit=wall_limit,
                      recording=recording, meta=meta)
    verdict = judge(ask, scenario_text(scenario), game.overview(), game.game_seconds,
                    duration, game.stopped)
    return GameResult(scenario.name, seed, game.game_seconds, game.wall_seconds, game.stopped,
                      verdict)
