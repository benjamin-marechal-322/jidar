"""Faire rejuger les parties d'une optimisation sans les rejouer (conception
9.6) : quand le juge change, les notes d'avant ne se comparent plus à celles
d'après. Le dossier de l'optimisation est recopié dans un nouveau — les
enregistrements des parties liés plutôt que copiés quand le système le
permet —, sans les réponses du juge, les synthèses, les notes ni le
classement ; chaque partie est rejugée sur sa vue d'ensemble, reconstruite
depuis son enregistrement (`recorded_overview`), plusieurs à la fois. Le
nouveau dossier est une optimisation comme une autre : elle se reprend, ou
fournit des départs."""

import os
import re
import shutil
import threading
import time
from collections.abc import Callable, Collection
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

from jidar.inference import InferenceService
from jidar.participants.llm import ModelSheet
from jidar.participants.llm.sheet import scenario_text
from jidar.recording import recorded_overview

from .boucle import FAILED_PREFIX, Optimisation, _failed, _read_json, _write_json
from .evaluation import Evaluation, GameResult
from .juge import Verdict

#: Ce qui n'est pas recopié : les réponses du juge, les synthèses de ses
#: rapports, les notes et le classement — tout cela est refait.
_NOT_COPIED = re.compile(r"(-juge-\d+\.txt|^synthese\.json|^evaluation\.json|^resume\.md)$")
#: Les parties à rejuger en même temps : le serveur les traite ensemble.
WORKERS = 6


def copy_folder(source: Path, dest: Path, aside: Collection[str] = ()) -> int:
    """Recopie le dossier d'une optimisation, sauf ce qui se refait
    (`_NOT_COPIED`), les candidats écartés (`aside`) et ce qui est déjà là ;
    un enregistrement de partie est lié (lien physique) quand le système le
    permet. Rend le nombre de fichiers recopiés."""
    count = 0
    for path in sorted(source.rglob("*")):
        relative = path.relative_to(source)
        target = dest / relative
        if relative.parts[:1] == ("candidats",) and len(relative.parts) > 1 and (
                relative.parts[1].removesuffix(".essai") in aside):
            continue
        if path.is_dir() or _NOT_COPIED.search(path.name) or target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if path.name.endswith(".json.gz"):
            try:
                os.link(path, target)
            except OSError:
                shutil.copy2(path, target)
        else:
            shutil.copy2(path, target)
        count += 1
    return count


def _stem(game: GameResult) -> str:
    """Le nom de fichier d'une partie : sa table, et sa série au-delà de la
    première (`Optimisation.evaluate`)."""
    return game.key if game.series == 0 else f"{game.key}-s{game.series}"


def contenders(source: Path, best: int, also: Collection[str] = ()) -> list[str]:
    """Les prétendants au haut du classement de l'optimisation `source` : ses
    `best` premiers, et les candidats nommés dans `also`."""
    run = Optimisation.open(source, None, log=lambda text: None)
    order = run.ranked(run.evaluated())
    unknown = sorted(set(also) - set(run.names()))
    if unknown:
        raise ValueError(f"candidats inconnus dans {source.name} : {unknown}")
    return order[:best] + [name for name in also if name not in order[:best]]


def rejudge(source: Path, dest: Path, service: InferenceService, workers: int = WORKERS,
            log: Callable[[str], None] = print,
            clock: Callable[[], float] = time.monotonic,
            keep: Collection[str] | None = None,
            judge_sheet: ModelSheet | None = None,
            reports: int | None = None) -> Optimisation:
    """Recopie l'optimisation `source` dans `dest` et y fait rejuger toutes les
    parties jouées — de ses seuls candidats `keep` s'il est donné : les
    autres sont écartés (`ecartes.json`), ni recopiés, ni réécrits, ni
    rejoués par la suite. Une partie en échec le reste (la boucle la
    rejouera à la reprise). Reprend où elle en était : un candidat dont
    l'évaluation est écrite dans `dest` est fait. Un serveur injoignable
    l'arrête. `judge_sheet` : la fiche du modèle qui juge, s'il n'est pas
    celui de l'optimisation (un autre modèle en juge, par exemple) ;
    `reports` : les rapports du juge par partie, s'ils ne sont pas ceux du
    cadre."""
    if not (source / "config.json").exists():
        raise ValueError(f"{source} : pas d'optimisation")
    stored = _read_json(dest / "ecartes.json", None)
    if keep is not None:
        everyone = sorted(p.name for p in (source / "candidats").iterdir()
                          if (p / "candidat.json").exists())
        aside = [name for name in everyone if name not in set(keep)]
        if stored is not None and sorted(stored) != aside:
            raise ValueError(f"{dest} : rejugement commencé avec d'autres candidats")
        dest.mkdir(parents=True, exist_ok=True)
        _write_json(dest / "ecartes.json", aside)
    copied = copy_folder(source, dest, stored or (aside if keep is not None else ()))
    run = Optimisation.open(dest, service, log=log, clock=clock)
    if judge_sheet is not None:
        run.judge_sheet = judge_sheet
    if reports is not None:
        run.judge_reports = reports
    scenarios = {spec.scenario.name: spec.scenario for spec in run.config.games}
    todo: list[tuple[str, int, GameResult]] = []
    results: dict[str, list[GameResult | None]] = {}
    for name in run.names():
        if (dest / "candidats" / name / "evaluation.json").exists():
            continue
        games = Evaluation.from_json(_read_json(
            source / "candidats" / name / "evaluation.json", [])).games
        results[name] = list(games)
        for index, game in enumerate(games):
            if not _failed(game):
                results[name][index] = None
                todo.append((name, index, game))
    run.log(f"rejugement de {source.name} par {run.judge_sheet.model} ({run.judge_reports} "
            f"rapports par partie) : {copied} fichiers recopiés, "
            f"{len(todo)} parties à rejuger ({len(results)} candidats), {workers} à la fois")
    lock = threading.Lock()
    started = clock()

    def one(name: str, index: int, game: GameResult) -> None:
        folder = dest / "candidats" / name / "parties"
        stem = _stem(game)
        path = folder / f"{stem}.json.gz"
        try:
            overview = recorded_overview(path)
        except (OSError, ValueError) as error:
            # sans enregistrement lisible, la partie est à rejouer
            verdict = Verdict(error=f"{FAILED_PREFIX} : rejugement impossible ({error})")
        else:
            verdict = run.judge_of(folder, stem)(scenario_text(scenarios[game.scenario]),
                                                 overview, game.game_seconds, game.stopped,
                                                 game.players)
        with lock:
            results[name][index] = replace(game, verdict=verdict)
            if all(item is not None for item in results[name]):
                _write_json(dest / "candidats" / name / "evaluation.json",
                            Evaluation(results[name]).to_json())
        before = game.verdict.overall
        after = f"{verdict.overall:.2f}" if not verdict.error else f"non jugée ({verdict.error})"
        run.log(f"{name} / {stem} : impression {before} → {after}")

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(one, *item) for item in todo]
        for future in futures:
            future.result()  # relance une panne du serveur
    # les candidats sans partie à rejuger (toutes en échec, ou aucune)
    for name, games in results.items():
        path = dest / "candidats" / name / "evaluation.json"
        if not path.exists():
            _write_json(path, Evaluation(games).to_json())
    (dest / "resume.md").write_text(run.summary(), encoding="utf-8")
    run.log(f"rejugement terminé en {clock() - started:.0f} s")
    return run
