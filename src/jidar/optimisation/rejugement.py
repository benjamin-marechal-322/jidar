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
import time
from collections.abc import Callable, Collection
from dataclasses import replace
from pathlib import Path

from jidar.inference import InferenceService

from .boucle import PENDING, Config, Optimisation, _failed, _read_json, _write_json
from .evaluation import Evaluation
from .juge import Verdict
from .serveurs import Servers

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
            judge_fiche: Path | None = None,
            reports: int | None = None,
            servers: Servers | None = None) -> Optimisation:
    """Recopie l'optimisation `source` dans `dest` et y fait rejuger toutes les
    parties jouées — de ses seuls candidats `keep` s'il est donné : les
    autres sont écartés (`ecartes.json`), ni recopiés, ni réécrits, ni
    rejoués par la suite. Une partie en échec le reste (la boucle la
    rejouera à la reprise). Reprend où elle en était : les parties encore à
    juger le sont (`Optimisation.judge_pending`). Un serveur injoignable
    l'arrête. `judge_fiche` : la fiche du modèle qui juge, s'il n'est pas
    celui du cadre, et `reports` : les rapports du juge par partie — le
    cadre du nouveau dossier les garde, pour la suite de l'optimisation."""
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
    config = Config.from_json(_read_json(dest / "config.json", None))
    changes = {}
    if judge_fiche is not None:
        changes["judge"] = str(judge_fiche.resolve())
    if reports is not None:
        changes["reports"] = reports
    if changes:
        _write_json(dest / "config.json", replace(config, **changes).to_json())
    run = Optimisation.open(dest, service, log=log, clock=clock, servers=servers)
    marked = 0
    for name in run.names():
        path = dest / "candidats" / name / "evaluation.json"
        if path.exists():
            continue  # commencé : ses parties encore à juger le seront
        evaluation = Evaluation.from_json(_read_json(
            source / "candidats" / name / "evaluation.json", []))
        evaluation.games = [game if _failed(game) else replace(game, verdict=Verdict(
            error=PENDING)) for game in evaluation.games]
        marked += sum(not _failed(game) for game in evaluation.games)
        _write_json(path, evaluation.to_json())
    run.log(f"rejugement de {source.name} : {copied} fichiers recopiés, {marked} parties "
            f"de plus à rejuger")
    started = clock()
    run.judge_pending(workers=workers)
    (dest / "resume.md").write_text(run.summary(), encoding="utf-8")
    run.log(f"rejugement terminé en {clock() - started:.0f} s")
    return run
