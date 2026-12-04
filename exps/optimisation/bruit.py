"""Mesure le bruit de l'évaluation (conception 9.3) : un même candidat, rejoué
sur chaque partie avec plusieurs graines, chaque partie jugée plusieurs
fois. L'écart entre graines dit le bruit des parties, l'écart entre
jugements d'une même partie celui du juge : ensemble, ils disent combien de
parties et de jugements il faut pour départager deux candidats.

Usage (serveur lancé), depuis la racine :

    uv run python exps/optimisation/bruit.py \
        exps/optimisation/resultats/essai6/candidats/g00-exemples

(une seule ligne pour PowerShell).

Options : `--graines 3`, `--jugements 3`, `--duree 150`, `--facteur 1`,
`--parties` (« scénario:Joueur+Joueur,… », par défaut celles de
`optimiser.py`). Les parties et les jugements sont
écrits dans `resultats/bruit-<horodatage>/` (non commité), le résumé à la
fin de `resume.txt`.
"""

import argparse
import json
import logging
import statistics
import sys
import time
from pathlib import Path

from optimiser import DEFAULT_GAMES, TOP_LOGPROBS, parse_games

from jidar.inference import Sampling, SGLangService
from jidar.optimisation.boucle import warnings_to_file
from jidar.optimisation.candidat import check
from jidar.optimisation.criteres import AXES
from jidar.optimisation.juge import judge
from jidar.optimisation.selection import axis_scores, criterion_means
from jidar.participants.llm import DATA_DIR, ModelSheet
from jidar.participants.llm.sheet import scenario_text
from jidar.table import play_table

RESULTS = Path(__file__).resolve().parent / "resultats"
#: Les graines des parties rejouées, loin de celles de l'optimisation (séries
#: 0 à 2 : 1 à 2004, `evaluation.series_seed`).
SEED_BASE = 5000
JUDGE_SAMPLING = Sampling(temperature=0.3)
JUDGE_TOKENS = 3000


def spread(values: list[float]) -> str:
    values = [v for v in values if v is not None]
    if not values:
        return "–"
    if len(values) == 1:
        return f"{values[0]:.2f}"
    return f"{statistics.mean(values):.2f} ± {statistics.stdev(values):.2f}"


def games_of(text: str) -> list[dict]:
    """Les parties de `--parties`, « scénario:Joueur+Joueur,… », dans la
    forme du fichier de paramètres d'`optimiser.py`."""
    games = []
    for item in filter(None, (part.strip() for part in text.split(","))):
        scenario, _, players = item.partition(":")
        games.append({"scenario": scenario.strip(),
                      "joueurs": [p.strip() for p in players.split("+") if p.strip()]})
    return games


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("candidat", help="le dossier d'un candidat (candidat.json, reglages.toml…)")
    parser.add_argument("--url", default="http://localhost:30000")
    parser.add_argument("--fiche", default=str(DATA_DIR / "modeles" / "gemma-4-26b-a4b.toml"))
    parser.add_argument("--parties", default=None,
                        help="« scénario:Joueur+Joueur,… » (celles d'optimiser.py par défaut)")
    parser.add_argument("--graines", type=int, default=3)
    parser.add_argument("--jugements", type=int, default=3)
    parser.add_argument("--duree", type=float, default=150.0)
    parser.add_argument("--facteur", type=float, default=1.0)
    args = parser.parse_args()

    folder = Path(args.candidat)
    sheet = check(folder, Path(args.fiche))
    model = ModelSheet.load(Path(args.fiche))
    games = parse_games(DEFAULT_GAMES if args.parties is None else games_of(args.parties))
    service = SGLangService(args.url, priority=True, top_logprobs=TOP_LOGPROBS)
    out = RESULTS / f"bruit-{time.strftime('%Y%m%d-%H%M%S')}"
    out.mkdir(parents=True)
    log = (out / "resume.txt").open("w", encoding="utf-8")
    handler = warnings_to_file(out / "avertissements.log")
    try:
        measure(args, games, sheet, model, service, out, log)
    finally:
        logging.getLogger().removeHandler(handler)
        handler.close()
        log.close()


def measure(args, games, sheet, model, service, out, log) -> None:
    """Joue, juge et résume (voir l'en-tête)."""
    name = Path(args.candidat).name

    def say(text: str) -> None:
        print(text, flush=True)
        log.write(text + "\n")
        log.flush()


    say(f"candidat {name}, {len(games)} parties × {args.graines} graines × "
        f"{args.jugements} jugements, {args.duree:.0f} s de jeu, borne ×{args.facteur:g}")
    results = []
    for game in games:
        for index in range(args.graines):
            seed = SEED_BASE + index
            started = time.monotonic()
            played = play_table(service, sheet, game.scenario, args.duree, seed=seed,
                                wall_limit=args.facteur * args.duree, players=game.players,
                                recording=out / f"{game.key}-{seed}.json.gz",
                                meta={"candidat": name})
            overview = played.overview()
            verdicts = [judge(service, model, scenario_text(game.scenario), overview,
                              played.game_seconds, game.players,
                              sampling=JUDGE_SAMPLING, tokens=JUDGE_TOKENS)
                        for _ in range(args.jugements)]
            row = {"partie": game.key, "graine": seed, "jeu": played.game_seconds,
                   "reel": played.wall_seconds, "arretee": played.stopped,
                   "verdicts": [v.to_json() for v in verdicts]}
            results.append(row)
            (out / "resultats.json").write_text(json.dumps(results, ensure_ascii=False, indent=1),
                                                encoding="utf-8")
            impressions = [v.overall for v in verdicts]
            say(f"{game.key} graine {seed} : {played.game_seconds:.0f} s de jeu en "
                f"{played.wall_seconds:.0f} s, impressions {impressions} "
                f"({time.monotonic() - started:.0f} s en tout)")

    say("\n## Bruit des parties (entre graines, moyenne des jugements) et du juge "
        "(entre jugements d'une même partie)")
    for game in games:
        rows = [r for r in results if r["partie"] == game.key]
        per_seed = []
        judge_spreads = []
        for row in rows:
            ok = [v for v in row["verdicts"] if not v["erreur"]]
            overall = [v["impression"] for v in ok]
            per_seed.append(statistics.mean(overall) if overall else None)
            if len(overall) > 1:
                judge_spreads.append(statistics.stdev(overall))
        say(f"- {game.key} : impression {spread(per_seed)} entre graines ; "
            f"écart du juge {spread(judge_spreads) if judge_spreads else '–'}")
        for axis in AXES:
            values = []
            for row in rows:
                ok = [v for v in row["verdicts"] if not v["erreur"]]
                if ok:
                    values.append(axis_scores(criterion_means(v["notes"] for v in ok))[axis])
            say(f"    {axis:8s} {spread(values)}")
    say(f"\nrésultats : {out}")


if __name__ == "__main__":
    sys.exit(main())
