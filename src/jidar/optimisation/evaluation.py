"""L'évaluation d'un candidat (conception 9.3) : des parties fixées — chacune
un scénario et ses joueurs —, sur la table LLM, d'une durée de jeu fixée et
bornée en temps réel, enregistrées, puis jugées ; et les notes qui en
découlent."""

import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from statistics import mean
from typing import Any

from jidar.inference import InferenceService
from jidar.participants.llm import ModelSheet
from jidar.participants.llm.sheet import scenario_text
from jidar.table import PLAYERS, play_table, seated

from .juge import Verdict
from .selection import axis_scores, criterion_means


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in text if not unicodedata.combining(ch)).lower()


def game_key(scenario: str, players: Sequence[str]) -> str:
    """Le nom d'une partie : son scénario (le nom du fichier, sans suffixe) et
    ses joueurs — « pont-des-corbeaux-yoko-xena »."""
    return "-".join([scenario.removesuffix(".md"), *(_plain(name) for name in players)])


@dataclass(frozen=True)
class GameSpec:
    """Une partie de l'évaluation : un scénario (son chemin) et ses joueurs,
    dans l'ordre de la table (conception 9.3)."""

    scenario: Path
    players: tuple[str, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "scenario", Path(self.scenario))
        seated(self.players)  # des joueurs de la table, sans répétition
        order = tuple(name for name in PLAYERS if name in self.players)
        object.__setattr__(self, "players", order)

    @property
    def key(self) -> str:
        return game_key(self.scenario.name, self.players)

    def to_json(self) -> dict[str, Any]:
        return {"scenario": str(self.scenario), "joueurs": list(self.players)}

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> "GameSpec":
        return cls(Path(data["scenario"]), tuple(data["joueurs"]))


#: L'écart entre les graines de deux séries de parties d'un même candidat :
#: série s, partie de rang i (à partir de 1) → graine s × SERIES_SEED + i.
SERIES_SEED = 1000


def series_seed(series: int, index: int) -> int:
    """La graine de la partie de rang `index` dans la série `series`."""
    return series * SERIES_SEED + index


@dataclass
class GameResult:
    """Une partie jouée et jugée : son scénario (le nom du fichier), ses
    joueurs, sa graine, la durée de jeu atteinte, le temps réel passé, si
    elle a été arrêtée faute de temps réel, et le jugement."""

    scenario: str
    seed: int
    game_seconds: float
    wall_seconds: float
    stopped: bool
    verdict: Verdict
    players: tuple[str, ...] = tuple(PLAYERS)

    @property
    def key(self) -> str:
        return game_key(self.scenario, self.players)

    @property
    def series(self) -> int:
        """La série de la partie : 0 pour la première, puis une par rejeu."""
        return self.seed // SERIES_SEED

    def to_json(self) -> dict[str, Any]:
        return {"scenario": self.scenario, "joueurs": list(self.players), "graine": self.seed,
                "jeu": self.game_seconds, "reel": self.wall_seconds, "arretee": self.stopped,
                "verdict": self.verdict.to_json()}

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> "GameResult":
        return cls(data["scenario"], data["graine"], data["jeu"], data["reel"],
                   data["arretee"], Verdict.from_json(data["verdict"]),
                   tuple(data.get("joueurs", PLAYERS)))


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
    game: GameSpec,
    seed: int,
    duration: float,
    wall_limit: float,
    judge_game: Callable[[str, str, float, bool, Sequence[str]], Verdict],
    recording: Path | None = None,
    meta: Mapping[str, Any] | None = None,
) -> GameResult:
    """Joue une partie du candidat chargé dans `sheet` et la fait juger :
    `judge_game(scénario, vue d'ensemble, durée atteinte, arrêtée, joueurs)`
    rend le jugement."""
    played = play_table(service, sheet, game.scenario, duration, seed=seed,
                        wall_limit=wall_limit, recording=recording, meta=meta,
                        players=game.players)
    verdict = judge_game(scenario_text(game.scenario), played.overview(), played.game_seconds,
                         played.stopped, game.players)
    return GameResult(game.scenario.name, seed, played.game_seconds, played.wall_seconds,
                      played.stopped, verdict, game.players)
