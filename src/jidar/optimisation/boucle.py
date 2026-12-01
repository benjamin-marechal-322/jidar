"""La boucle d'optimisation (conception 9) : des candidats de départ, puis,
génération après génération, des candidats écrits par le générateur au vu
des meilleurs ; chacun joué sur les mêmes scénarios et jugé ; le carnet
d'enseignements récrit après chaque génération.

Tout l'état est dans le dossier de l'optimisation, écrit au fur et à mesure :
une optimisation interrompue reprend où elle en était. Une panne du serveur
l'arrête proprement, sans noter la partie en cours ; à la reprise, les parties
notées en échec — panne du serveur, défaut de code corrigé depuis — sont
rejouées, leur résultat remplace l'échec.

    config.json            le cadre : fiche, scénarios, durées, effectifs
    carnet.md              le carnet d'enseignements courant
    carnets/gNN.md         le carnet après la génération NN
    candidats/<nom>/       un candidat (candidat.py), son evaluation.json,
                           l'enregistrement de ses parties et les réponses
                           brutes du juge (parties/)
    generations/gNN/       les réponses brutes du générateur et du carnet
    resume.md              le classement, récrit après chaque génération
    journal.txt            le journal
"""

import json
import logging
import shutil
import threading
import time
import traceback
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from jidar.inference import InferenceService, Sampling, ServerUnreachable, SGLangError
from jidar.participants.llm import ModelSheet

from .candidat import Candidate, check
from .chat import chat
from .criteres import AXES
from .evaluation import Evaluation, GameResult, GameSpec, play_and_judge, series_seed
from .generateur import (
    REPAIRED,
    SYNTHESIS_SYSTEM,
    Intention,
    Shown,
    answer_pattern,
    candidate_request,
    context_text,
    generate,
    intentions_pattern,
    intentions_text,
    judged_count,
    notebook_text,
    parse_notebook,
    parse_synthesis,
    plan,
    synthesis_text,
    task_text,
    user_text,
)
from .juge import Verdict, judge
from .selection import fronts, ranking

JUDGE_SAMPLING = Sampling(temperature=0.3)
JUDGE_TOKENS = 3000
GENERATOR_SAMPLING = Sampling(temperature=1.0, top_p=0.95)
GENERATOR_TOKENS = 12000
#: l'appel « intentions » : sa réponse, et la place que la liste des
#: intentions prend dans les appels « candidat »
INTENTIONS_TOKENS = 3000
INTENTIONS_RESERVE = 4000
#: les tentatives de chaque appel « candidat », son intention gardée
CANDIDATE_ATTEMPTS = 3
NOTEBOOK_SAMPLING = Sampling(temperature=0.7)
NOTEBOOK_TOKENS = 2500
SYNTHESIS_SAMPLING = Sampling(temperature=0.3)
SYNTHESIS_TOKENS = 1500
#: La longueur de contexte du serveur (`--context-length`) : le prompt du
#: générateur et sa réponse doivent y tenir, avec une marge pour le gabarit.
CONTEXT_TOKENS = 65536
CONTEXT_MARGIN = 512
FAILED_PREFIX = "partie en échec"


def _failed(game: GameResult) -> bool:
    """Une partie notée en échec : panne du serveur, défaut de code."""
    return game.verdict.error.startswith(FAILED_PREFIX)


@dataclass
class Config:
    """Le cadre d'une optimisation, fixé à sa création : la fiche du modèle,
    les parties (un scénario et ses joueurs chacune ; graine = son rang à
    partir de 1), la durée de jeu d'une partie, le facteur de sa borne en
    temps réel, le nombre de candidats par génération, celui des meilleurs
    montrés au générateur et celui des mal classés montrés pour contraste,
    le nombre de séries de parties au plus qu'un meilleur candidat joue :
    à chaque génération, ceux du haut du classement rejouent une série,
    d'autres graines, jusqu'à ce plafond (conception 9.5) ; et le nombre de
    rapports que le juge écrit par partie, dont il moyenne les notes
    (conception 9.3)."""

    fiche: str
    games: list[GameSpec]
    duration: float = 150.0
    factor: float = 1.0
    candidates: int = 6
    best: int = 6
    contrast: int = 1
    series: int = 3
    reports: int = 3

    def __post_init__(self) -> None:
        keys = [game.key for game in self.games]
        if not keys or len(set(keys)) != len(keys):
            raise ValueError(f"parties absentes ou répétées : {keys}")

    def to_json(self) -> dict[str, Any]:
        return {**asdict(self), "games": [game.to_json() for game in self.games]}

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> "Config":
        """Le cadre enregistré ; un cadre d'avant les séries rejouées et le
        contraste les garde éteints (sinon une reprise lancerait des rejeux
        rétroactifs), un cadre d'avant les rapports multiples en garde un."""
        data = {"series": 1, "contrast": 0, "reports": 1, **data}
        if "games" not in data:
            raise ValueError("cadre d'avant le 30 novembre (des scénarios sans joueurs) : "
                             "à recommencer dans un dossier neuf")
        return cls(**{**data, "games": [GameSpec.from_json(g) for g in data["games"]]})


def _read_json(path: Path, default: Any) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    temporary.replace(path)


def seed_intention(path: Path) -> str:
    """L'intention d'un candidat de départ tiré d'un fichier de réglages : le
    premier paragraphe de commentaires du fichier."""
    lines = []
    for line in path.read_text(encoding="utf-8").split("\n"):
        if not line.startswith("#"):
            break
        lines.append(line.lstrip("# ").strip())
    return " ".join(line for line in lines if line) or f"Les réglages de {path.name}."


def seed_candidate(path: Path) -> Candidate:
    """Un candidat de départ : un dossier de candidat, ou un fichier de
    réglages de jeu ; nommé d'après lui, de génération 0 (un départ d'une
    autre optimisation garde son nom : `g00-pense-bete`, `g00-g07-02`)."""
    if path.is_dir():
        candidate = Candidate.read(path)
    else:
        candidate = Candidate.from_settings(path.stem, seed_intention(path), path)
    name = path.stem if path.stem.startswith("g00-") else f"g00-{path.stem}"
    candidate.name, candidate.generation, candidate.parents = name, 0, []
    return candidate


#: Les avertissements des participants LLM (question mal comprise, réserve
#: sans fin de mot…) : fréquents, utiles pour un diagnostic, envahissants à la
#: console.
QUIET_LOGGERS = ("jidar.participants.llm",)


def warnings_to_file(path: Path) -> logging.Handler:
    """Envoie les avertissements de JIDAR dans `path`, horodatés ; à la
    console, seulement ceux qui ne viennent pas des participants LLM. Rend le
    gestionnaire du fichier (à retirer avec `logging.getLogger().removeHandler`)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.setLevel(min(root.level or logging.WARNING, logging.WARNING))
    to_file = logging.FileHandler(path, encoding="utf-8")
    to_file.setLevel(logging.WARNING)
    to_file.setFormatter(logging.Formatter("%(asctime)s %(name)s : %(message)s", "%H:%M:%S"))
    root.addHandler(to_file)
    if not any(getattr(h, "jidar_console", False) for h in root.handlers):
        console = logging.StreamHandler()
        console.setLevel(logging.WARNING)
        console.addFilter(lambda record: not record.name.startswith(QUIET_LOGGERS))
        console.jidar_console = True
        root.addHandler(console)
    return to_file


def generation_of(name: str) -> int:
    return int(name[1:3])


class Optimisation:
    """Une optimisation, dans son dossier."""

    def __init__(self, folder: Path, config: Config, service: InferenceService,
                 log: Callable[[str], None] = print,
                 clock: Callable[[], float] = time.monotonic):
        self.folder = folder
        self.config = config
        self.service = service
        self.clock = clock
        self._log = log
        self.fiche = Path(config.fiche)
        self.games = list(config.games)
        self.sheet = ModelSheet.load(self.fiche)
        #: la fiche du modèle qui juge : celle de l'optimisation, sauf si un
        #: autre modèle juge (9.6)
        self.judge_sheet = self.sheet
        #: les rapports du juge par partie : ceux du cadre, sauf au rejugement
        self.judge_reports = config.reports
        #: les réponses du générateur sont contraintes, tant que le serveur
        #: accepte la contrainte
        self._constraints = True
        self._journal = threading.Lock()  # les candidats s'écrivent en parallèle
        folder.mkdir(parents=True, exist_ok=True)
        _write_json(folder / "config.json", config.to_json())

    @classmethod
    def open(cls, folder: Path, service: InferenceService, config: Config | None = None,
             **options) -> "Optimisation":
        """L'optimisation du dossier : son cadre enregistré s'il y en a un
        (`config` doit alors être None ou le même), sinon `config`."""
        stored = _read_json(folder / "config.json", None)
        if stored is not None:
            if config is not None and config.to_json() != stored:
                raise ValueError(f"{folder} : une optimisation d'un autre cadre s'y trouve")
            config = Config.from_json(stored)
        if config is None:
            raise ValueError(f"{folder} : pas d'optimisation, et pas de cadre pour en créer une")
        return cls(folder, config, service, **options)

    def log(self, text: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        with self._journal:
            with (self.folder / "journal.txt").open("a", encoding="utf-8") as journal:
                journal.write(f"{stamp} {text}\n")
            self._log(f"{stamp} {text}")

    # --- les candidats et leurs évaluations ---

    @property
    def candidates_dir(self) -> Path:
        return self.folder / "candidats"

    def names(self, generation: int | None = None) -> list[str]:
        """Les candidats écrits, d'une génération ou de toutes."""
        if not self.candidates_dir.exists():
            return []
        found = sorted(p.name for p in self.candidates_dir.iterdir()
                       if (p / "candidat.json").exists() and not p.name.endswith(".essai"))
        return [n for n in found if generation is None or generation_of(n) == generation]

    @property
    def set_aside(self) -> set[str]:
        """Les candidats écartés de l'optimisation (`ecartes.json`) : laissés
        de côté au rejugement (9.6), ils ne sont ni réécrits, ni rejoués."""
        return set(_read_json(self.folder / "ecartes.json", []))

    def candidate(self, name: str) -> Candidate:
        return Candidate.read(self.candidates_dir / name)

    def evaluation(self, name: str) -> Evaluation:
        path = self.candidates_dir / name / "evaluation.json"
        return Evaluation.from_json(_read_json(path, []))

    def series_done(self, evaluation: Evaluation) -> int:
        """Le nombre de séries de parties jouées en entier, à la suite ; une
        partie en échec n'est pas jouée (elle sera rejouée)."""
        played = {(game.key, game.series) for game in evaluation.games if not _failed(game)}
        count = 0
        while all((spec.key, count) in played for spec in self.games):
            count += 1
        return count

    def evaluated(self, until: int | None = None) -> dict[str, Evaluation]:
        """Les candidats dont la première série de parties est jouée en
        entier, des générations antérieures à `until` (toutes s'il est
        None) ; leurs notes portent sur toutes leurs parties."""
        out = {}
        for name in self.names():
            if until is not None and generation_of(name) >= until:
                continue
            evaluation = self.evaluation(name)
            if self.series_done(evaluation) >= 1:
                out[name] = evaluation
        return out

    def ranked(self, evaluations: Mapping[str, Evaluation]) -> list[str]:
        return ranking({n: e.axes() for n, e in evaluations.items()},
                       {n: e.overall() for n, e in evaluations.items()})

    # --- les étapes ---

    def seed(self, paths: list[Path]) -> None:
        """Écrit les candidats de départ qui ne le sont pas encore."""
        for path in paths:
            candidate = seed_candidate(path)
            folder = self.candidates_dir / candidate.name
            if (folder / "candidat.json").exists() or candidate.name in self.set_aside:
                continue
            # écrit à part, et renommé une fois chargé : un départ invalide
            # arrête la boucle ici, sans rester dans le dossier
            trial = self.candidates_dir / f"{candidate.name}.essai"
            candidate.write(trial)
            try:
                check(trial, self.fiche)
            except ValueError as error:
                shutil.rmtree(trial, ignore_errors=True)
                raise ValueError(f"départ invalide, {path} : {error}") from None
            trial.rename(folder)
            self.log(f"candidat de départ {candidate.name} ({path})")

    def evaluate(self, name: str, series: int = 0) -> Evaluation:
        """Joue et fait juger les parties de la série `series` du candidat qui
        ne le sont pas encore (graines : `series_seed`). Une partie notée en
        échec (panne du serveur, défaut de code corrigé depuis) est rejouée :
        son résultat remplace l'échec, les autres parties tiennent. Un
        serveur injoignable arrête la boucle sans noter la partie en cours
        (conception 9.5)."""
        folder = self.candidates_dir / name
        path = folder / "evaluation.json"
        evaluation = self.evaluation(name)
        sheet = check(folder, self.fiche)
        (folder / "parties").mkdir(exist_ok=True)
        duration = self.config.duration
        games = {(game.key, game.series): game for game in evaluation.games
                 if not _failed(game)}
        for index, spec in enumerate(self.games, start=1):
            if (spec.key, series) in games:
                continue
            started = self.clock()
            stem = spec.key if series == 0 else f"{spec.key}-s{series}"
            try:
                result = play_and_judge(
                    self.service, sheet, spec, series_seed(series, index), duration,
                    self.config.factor * duration,
                    self.judge_of(folder / "parties", stem),
                    recording=folder / "parties" / f"{stem}.json.gz",
                    meta={"candidat": name, "reglages_fichier": str(folder / "reglages.toml")})
            except ServerUnreachable:
                raise  # le serveur est mort : la boucle s'arrête, la partie n'est pas notée
            except Exception as error:  # une partie en échec ne doit pas arrêter la nuit
                self.log(f"{name} / {spec.key} : partie en échec\n"
                         + traceback.format_exc())
                # en échec, pas arrêtée faute de temps : `stopped` faux
                result = GameResult(spec.scenario.name, series_seed(series, index), 0.0,
                                    self.clock() - started, False,
                                    Verdict(error=f"{FAILED_PREFIX} : {error!r}"), spec.players)
            games[(spec.key, series)] = result
            failed = [game for game in evaluation.games if _failed(game)
                      and (game.key, game.series) not in games]
            evaluation.games = sorted([*games.values(), *failed],
                                      key=lambda game: (game.series, self._rank(game.key)))
            _write_json(path, evaluation.to_json())
            verdict = result.verdict
            judged = (f"impression {verdict.overall:.2f}" if not verdict.error
                      else f"non jugée : {verdict.error}")
            self.log(f"{name} / {stem} : {result.game_seconds:.0f} s de jeu en "
                     f"{result.wall_seconds:.0f} s{' (arrêtée)' if result.stopped else ''}, "
                     f"{judged} ({self.clock() - started:.0f} s en tout)")
        return evaluation

    def judge_of(self, folder: Path, stem: str
                 ) -> Callable[[str, str, float, bool, Sequence[str]], Verdict]:
        """Le juge d'une partie (`juge.judge`, modèle `judge_sheet`), qui garde
        chaque essai — rapport, notes et probabilités — dans `folder`
        (`{stem}-juge-N.txt`, à la suite d'une session précédente)."""
        count = len(list(folder.glob(f"{stem}-juge-*.txt"))) if folder.exists() else 0
        lock = threading.Lock()

        def record(text: str) -> None:
            nonlocal count
            with lock:
                count += 1
                folder.mkdir(parents=True, exist_ok=True)
                (folder / f"{stem}-juge-{count}.txt").write_text(text, encoding="utf-8")

        def judge_game(scenario: str, overview: str, game_seconds: float, stopped: bool,
                       players: Sequence[str]) -> Verdict:
            return judge(self.service, self.judge_sheet, scenario, overview, game_seconds,
                         self.config.duration, stopped, players, sampling=JUDGE_SAMPLING,
                         tokens=JUDGE_TOKENS, reports=self.judge_reports, record=record)
        return judge_game

    def _asker(self, folder: Path, stem: str, tokens: int, sampling: Sampling,
               constraint: str | None = None) -> Callable[[str, str], str]:
        """Un interrogateur qui garde chaque réponse brute dans `folder`, à la
        suite de celles d'une session précédente ; `constraint` : l'expression
        régulière que suit la réponse."""
        count = len(list(folder.glob(f"{stem}-*.txt"))) if folder.exists() else 0

        def ask(system: str, user: str) -> str:
            nonlocal count
            count += 1
            used = constraint if self._constraints else None
            try:
                answer = chat(self.service, self.sheet, system, user, tokens, sampling, used)
            except ServerUnreachable:
                raise
            except SGLangError as error:
                if used is None or "HTTP 4" not in str(error):
                    raise
                # le serveur refuse la contrainte : sans elle, pour toute la suite
                self._constraints = False
                self.log(f"contrainte de réponse refusée par le serveur ({error}) : "
                         f"réponses libres, vérifiées après coup")
                answer = chat(self.service, self.sheet, system, user, tokens, sampling)
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{stem}-{count}.txt").write_text(answer, encoding="utf-8")
            return answer
        return ask

    def generate(self, generation: int) -> None:
        """Écrit les candidats de la génération qui ne le sont pas encore, au vu
        des meilleurs candidats des générations précédentes (conception 9.4) :
        un appel décide de leurs intentions, puis un appel par candidat, en
        parallèle, réalise la sienne."""
        answers = self.folder / "generations" / f"g{generation:02d}"
        missing = [f"g{generation:02d}-{index:02d}"
                   for index in range(1, self.config.candidates + 1)]
        aside = self.set_aside
        missing = [name for name in missing
                   if not (self.candidates_dir / name / "candidat.json").exists()
                   and not (answers / f"{name}.abandon").exists() and name not in aside]
        if not missing:
            return  # rien à écrire : pas de synthèse à refaire pour rien
        evaluations = self.evaluated(until=generation)
        order = self.ranked(evaluations)
        worst = order[self.config.best:][-self.config.contrast:] if self.config.contrast else []

        def shown_of(name: str) -> Shown:
            return Shown(self.candidate(name), evaluations[name], order.index(name) + 1,
                         self.synthesis(name, evaluations[name]))
        shown = [shown_of(n) for n in order[: self.config.best]]
        contrast = [shown_of(n) for n in worst]
        task = task_text(self.games, self.config.duration, self.config.factor)
        carnet = self.notebook()
        context = context_text(carnet, shown, len(order), self.config.duration, contrast)
        while (not self._fits(task, context, INTENTIONS_RESERVE)
               and (contrast or len(shown) > 1)):
            dropped = (contrast or shown).pop()  # le contraste d'abord, puis le moins bien
            self.log(f"g{generation:02d} : prompt trop long, {dropped.candidate.name} n'est "
                     f"pas montré")
            context = context_text(carnet, shown, len(order), self.config.duration, contrast)
        intentions = self.intentions(generation, task, context,
                                     [item.candidate.name for item in shown + contrast])
        if intentions is None:
            self._generate_one_by_one(generation, missing, task, carnet, shown, contrast,
                                      len(order))
            return
        with ThreadPoolExecutor(max_workers=len(missing)) as pool:
            futures = [pool.submit(self._realize, generation, name, task, context, intentions)
                       for name in missing]
            for future in futures:
                future.result()  # relance une panne du serveur

    def intentions(self, generation: int, task: str, context: str,
                   known: list[str]) -> list[Intention] | None:
        """Les intentions des candidats de la génération : celles déjà décidées
        (`intentions.json`, pour une reprise), sinon demandées au générateur ;
        None s'il n'en rend pas de valables."""
        answers = self.folder / "generations" / f"g{generation:02d}"
        path = answers / "intentions.json"
        stored = _read_json(path, None)
        if stored is not None:
            return [Intention.from_json(item) for item in stored]
        count = self.config.candidates
        started = self.clock()
        intentions, errors = plan(
            self._asker(answers, "intentions", INTENTIONS_TOKENS, GENERATOR_SAMPLING,
                        intentions_pattern(count)),
            task, intentions_text(context, count), count, known)
        for error in errors:
            self.log(f"g{generation:02d} : intentions refusées : {error}")
        if intentions is None:
            self.log(f"g{generation:02d} : pas d'intentions valables — les candidats sont "
                     f"écrits un à un")
            return None
        answers.mkdir(parents=True, exist_ok=True)
        _write_json(path, [intention.to_json() for intention in intentions])
        self.log(f"g{generation:02d} : intentions décidées en {self.clock() - started:.0f} s")
        return intentions

    def _realize(self, generation: int, name: str, task: str, context: str,
                 intentions: list[Intention]) -> None:
        """Écrit le candidat `name`, qui réalise l'intention de son rang."""
        index = int(name.rsplit("-", 1)[1])
        intention = intentions[index - 1]
        answers = self.folder / "generations" / f"g{generation:02d}"
        user = candidate_request(context, name, index, intentions)
        self._write(generation, name, task, user, list(intention.bases), answers,
                    attempts=CANDIDATE_ATTEMPTS)

    def _write(self, generation: int, name: str, task: str, user: str, parents: list[str],
               answers: Path, attempts: int = 2) -> None:
        """Fait écrire le candidat `name` par le générateur, le range parmi les
        candidats, ou l'abandonne pour de bon (une reprise ne le retente pas)."""
        trial = self.candidates_dir / f"{name}.essai"
        started = self.clock()
        candidate, errors = generate(
            self._asker(answers, name, GENERATOR_TOKENS, GENERATOR_SAMPLING,
                        answer_pattern()), task, user,
            name, parents, generation, trial, self.fiche, attempts)
        for error in errors:
            self.log(f"{name} : {error}" if error.startswith(REPAIRED)
                     else f"{name} : réponse refusée : {error}")
        if candidate is None:
            shutil.rmtree(trial, ignore_errors=True)
            answers.mkdir(parents=True, exist_ok=True)
            (answers / f"{name}.abandon").write_text("\n".join(errors), encoding="utf-8")
            self.log(f"{name} : abandonné")
            return
        trial.rename(self.candidates_dir / name)
        self.log(f"{name} écrit en {self.clock() - started:.0f} s : {candidate.intention}")

    def _generate_one_by_one(self, generation: int, missing: list[str], task: str,
                             carnet: str, shown: list[Shown], contrast: list[Shown],
                             total: int) -> None:
        """Le repli quand le générateur ne rend pas d'intentions valables : les
        candidats écrits un à un, chacun voyant ceux déjà proposés."""
        answers = self.folder / "generations" / f"g{generation:02d}"
        for name in missing:
            proposed = [self.candidate(n) for n in self.names(generation)]
            user = user_text(name, carnet, shown, total, proposed, self.config.duration,
                             contrast)
            while not self._fits(task, user) and (contrast or len(shown) > 1):
                dropped = (contrast or shown).pop()
                self.log(f"{name} : prompt trop long, {dropped.candidate.name} n'est pas montré")
                user = user_text(name, carnet, shown, total, proposed, self.config.duration,
                                 contrast)
            self._write(generation, name, task, user, [item.candidate.name for item in shown],
                        answers)

    def _fits(self, task: str, user: str, reserve: int = 0) -> bool:
        """Le prompt du générateur, `reserve` tokens de plus et sa réponse
        tiennent-ils dans le contexte du serveur ?"""
        tokens = len(self.service.tokenize(task + user)) + reserve
        return tokens + GENERATOR_TOKENS + CONTEXT_MARGIN <= CONTEXT_TOKENS

    def synthesis(self, name: str, evaluation: Evaluation) -> str | None:
        """La synthèse des rapports des parties du candidat (conception 9.4),
        gardée dans son dossier (`synthese.json`) et refaite quand il a joué
        de nouvelles parties ; None si le modèle n'en rend pas de lisible —
        le générateur voit alors un rapport par composition."""
        folder = self.candidates_dir / name
        path = folder / "synthese.json"
        count = judged_count(evaluation)
        stored = _read_json(path, None)
        if stored is not None and stored["parties"] == count:
            return stored["texte"]
        if count == 0:
            return None
        ask = self._asker(folder / "parties", "synthese", SYNTHESIS_TOKENS, SYNTHESIS_SAMPLING)
        try:
            text = parse_synthesis(ask(SYNTHESIS_SYSTEM, synthesis_text(
                self.candidate(name), evaluation, self.config.duration)))
        except ServerUnreachable:
            raise
        except (ValueError, SGLangError) as error:
            self.log(f"{name} : synthèse illisible ({error}) — un rapport par composition")
            return None
        _write_json(path, {"parties": count, "texte": text})
        return text

    def notebook(self) -> str:
        path = self.folder / "carnet.md"
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def update_notebook(self, generation: int) -> None:
        """Récrit le carnet d'après les résultats de la génération, une fois."""
        done = self.folder / "carnets" / f"g{generation:02d}.md"
        if done.exists():
            return
        evaluations = self.evaluated()
        order = self.ranked(evaluations)
        results = [(self.candidate(n), evaluations[n], order.index(n) + 1)
                   for n in order if generation_of(n) == generation]
        carnet = self.notebook()
        if results:
            user = notebook_text(generation, results, carnet, self.config.duration)
            ask = self._asker(self.folder / "generations" / f"g{generation:02d}", "carnet",
                              NOTEBOOK_TOKENS, NOTEBOOK_SAMPLING)
            task = task_text(self.games, self.config.duration, self.config.factor)
            try:
                carnet = parse_notebook(ask(task, user))
            except ServerUnreachable:
                raise
            except (ValueError, SGLangError) as error:
                self.log(f"carnet de la génération {generation} : gardé tel quel ({error})")
        done.parent.mkdir(parents=True, exist_ok=True)
        done.write_text(carnet, encoding="utf-8")
        (self.folder / "carnet.md").write_text(carnet, encoding="utf-8")
        self.log(f"carnet récrit après la génération {generation}")

    def _rank(self, key: str) -> int:
        keys = [spec.key for spec in self.games]
        return keys.index(key) if key in keys else len(keys)

    def replay(self, generation: int) -> None:
        """Au début de la génération : les meilleurs candidats des générations
        précédentes qui n'ont pas joué toutes leurs séries en rejouent une,
        d'autres graines (conception 9.5). La liste est fixée une fois par
        génération (`generations/gNN/rejeux.json`) : une reprise finit les
        mêmes rejeux."""
        path = self.folder / "generations" / f"g{generation:02d}" / "rejeux.json"
        planned = _read_json(path, None)
        if planned is None:
            evaluations = self.evaluated(until=generation)
            planned = []
            for name in self.ranked(evaluations)[: self.config.best]:
                done = self.series_done(evaluations[name])
                if done < self.config.series:
                    planned.append({"candidat": name, "serie": done})
            _write_json(path, planned)
            if planned:
                self.log(f"génération {generation} : rejeux de "
                         + ", ".join(f"{p['candidat']} (série {p['serie'] + 1})"
                                     for p in planned))
        aside = self.set_aside
        for item in planned:
            if item["candidat"] not in aside:
                self.evaluate(item["candidat"], item["serie"])

    def summary(self) -> str:
        """Le classement de tous les candidats évalués, en markdown."""
        evaluations = self.evaluated()
        scores = {n: e.axes() for n, e in evaluations.items()}
        front_of = {n: i for i, front in enumerate(fronts(scores), start=1) for n in front}
        rows = ["| rang | candidat | front | " + " | ".join(AXES) + " | impression | parties "
                "| arrêtées | intention |", "|" + " --- |" * (len(AXES) + 7)]
        for rank, name in enumerate(self.ranked(evaluations), start=1):
            evaluation = evaluations[name]
            axes = " | ".join("–" if v is None else f"{v:.2f}" for v in scores[name].values())
            overall = evaluation.overall()
            stopped = sum(game.stopped for game in evaluation.judged())
            intention = self.candidate(name).intention
            short = intention if len(intention) <= 140 else intention[:139] + "…"
            rows.append(f"| {rank} | {name} | {front_of[name]} | {axes} | "
                        f"{'–' if overall is None else f'{overall:.2f}'} | "
                        f"{len(evaluation.judged())} | {stopped} | "
                        f"{short.replace('|', '/')} |")
        return ("# Optimisation — classement\n\n" + "\n".join(rows)
                + "\n\n## Carnet d'enseignements\n\n" + (self.notebook() or "(vide)") + "\n")

    def run(self, generations: int, seeds: list[Path]) -> None:
        """Mène l'optimisation jusqu'à la génération `generations` comprise (0 :
        les seuls candidats de départ), en reprenant où elle en était. Un
        serveur injoignable l'arrête proprement : une ligne dans le journal,
        puis la même commande, après la reprise du serveur, reprend (conception
        9.5)."""
        self.seed(seeds)
        if not self.names(0):
            raise ValueError("aucun candidat de départ")
        for generation in range(generations + 1):
            try:
                if generation > 0:
                    self.replay(generation)
                    self.generate(generation)
                for name in self.names(generation):
                    self.evaluate(name)
                self.update_notebook(generation)
            except ServerUnreachable:
                self.log("serveur injoignable : arrêt ; relancer le serveur, "
                         "puis la même commande pour reprendre")
                return
            (self.folder / "resume.md").write_text(self.summary(), encoding="utf-8")
            self.log(f"génération {generation} terminée")
        # les meilleurs de la dernière génération rejouent aussi : le haut du
        # classement final ne repose pas sur une seule série
        try:
            self.replay(generations + 1)
        except ServerUnreachable:
            self.log("serveur injoignable : arrêt ; relancer le serveur, "
                     "puis la même commande pour reprendre")
            return
        (self.folder / "resume.md").write_text(self.summary(), encoding="utf-8")
        self.log("rejeux finaux terminés")


def seed_paths(paths: list[Path]) -> list[Path]:
    """Les départs désignés par des chemins : un fichier de réglages ou un
    dossier de candidat est un départ ; un autre dossier en contient, dans
    l'ordre des noms."""
    out = []
    for path in paths:
        if path.is_dir() and not (path / "candidat.json").exists():
            out += sorted(p for p in path.iterdir()
                          if (p.is_dir() and (p / "candidat.json").exists())
                          or p.suffix == ".toml")
        else:
            out.append(path)
    return out
