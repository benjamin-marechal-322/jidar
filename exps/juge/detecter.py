"""Pose au modèle, sur chaque exemple et chaque partie, une seule question
par travers (`detecteurs.toml`) : sait-il reconnaître ce travers-là, quand
on l'interroge sur lui seul (Benjamin, 5 décembre) ?

Usage, depuis la racine du dépôt : un seul argument, le fichier des
paramètres de l'essai, dans `exps/juge/essais/` (commité) :

    uv run python exps/juge/detecter.py exps/juge/essais/detecteurs.toml

Le fichier (TOML), chemins depuis la racine du dépôt, une clé inconnue
arrête tout : `dossier` (obligatoire, dans `exps/juge/resultats/`),
`juge` (la fiche du modèle interrogé), `serveurs`, `url`, `tirages`
(analyses tirées par question, dont les probabilités sont moyennées),
`detecteurs` (des clés de `detecteurs.toml`, tous par défaut), `exemples`
(motifs de noms, tous par défaut), `parties` (enregistrements),
`mesures` (les mesures calculées sur le transcript dans le message),
`paralleles`.

Pour chaque question : quelques analyses tirées (un paragraphe, puis
« Réponse : »), et après chacune la probabilité de « oui » (le travers est
là) et de « non », lues comme les notes du juge (conception 9.3) et
moyennées ; la probabilité de « oui » lue aussi sans analyse, à titre de
mesure. Dans le dossier : chaque analyse (`<détecteur>-<élément>-N.txt`),
`resultats.json`, `resume.md` (pour chaque détecteur, la probabilité de
« oui » sur ses exemples, ses témoins et les autres ; puis la matrice) et
`journal.txt`. Interrompu, il reprend.
"""

import json
import sys
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from juger import ROOT, Item, example_items, game_item

from jidar.inference import CancelToken, SGLangService
from jidar.optimisation.boucle import JUDGE_SAMPLING
from jidar.optimisation.juge import _prefixes, answer_paths, answer_probabilities, user_text
from jidar.optimisation.mesures import measures_text
from jidar.optimisation.serveurs import Servers, load_servers
from jidar.participants.llm import ModelSheet
from jidar.participants.llm.sheet import scenario_text

HERE = Path(__file__).resolve().parent
DETECTORS = HERE / "detecteurs.toml"
#: La réponse après l'analyse, et ses deux valeurs.
ANSWER = "Réponse :"
YES, NO = "oui", "non"
#: L'analyse : un paragraphe, puis la ligne de la réponse (contrainte).
ANALYSIS_PATTERN = r"[^\n]+\n\n" + ANSWER
#: Les tokens d'une analyse au plus.
ANALYSIS_TOKENS = 1200

SYSTEM = """Tu examines le transcript d'une partie de jeu de rôle sur table, jouée à l'oral \
et en direct par des IA : une maîtresse du jeu, Vera, et un à quatre joueurs. On te donne le \
scénario, que seule la maîtresse du jeu connaît — les joueurs ne savent que ce qui a été dit \
à la table —, les participants et le tempérament de chacun, puis le transcript, avec les \
pensées des participants (que les autres n'entendent pas).

Le transcript se lit ainsi : « [Yoko parle] … » ce que dit Yoko ; « [MJ Vera parle] … » la \
maîtresse du jeu ; « [Silence 2,3 s] » un silence, avec en retrait les gestes qui y ont lieu \
et les pensées (« [1,1 s -> 5,6 s : Zorro pense] … ») ; « [Xéna lève la main] », \
« [Walter coupe la parole] », « [Yoko s'interrompt] » s'insèrent dans la parole. On ne te \
montre que le début de la partie, coupé à une durée fixe : cette coupure n'est pas un défaut.

On te pose une seule question, sur un travers précis : réponds-y pour ce transcript, sans \
t'occuper d'autre chose. Ta réponse : une courte analyse, en un seul paragraphe, qui \
s'appuie sur des passages précis du transcript ; puis une ligne vide, et « Réponse : oui » \
si le travers est présent, « Réponse : non » sinon."""


@dataclass
class Detector:
    key: str
    travers: str
    question: str
    examples: list[str]
    witnesses: list[str] = field(default_factory=list)


def load_detectors(path: Path = DETECTORS) -> list[Detector]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    out = []
    for item in data["detecteur"]:
        unknown = set(item) - {"cle", "travers", "question", "exemples", "temoins"}
        if unknown:
            raise ValueError(f"{path} : clés inconnues {sorted(unknown)}")
        out.append(Detector(item["cle"], item["travers"], item["question"], item["exemples"],
                            item.get("temoins", [])))
    return out


@dataclass
class Parameters:
    dossier: str
    juge: str = "data/modeles/qwen3.8-27b-int4.toml"
    serveurs: str | None = None
    url: str = "http://localhost:30000"
    tirages: int = 5
    detecteurs: list[str] = field(default_factory=list)
    exemples: list[str] = field(default_factory=lambda: ["*"])
    parties: list[str] = field(default_factory=list)
    mesures: bool = False
    paralleles: int = 6

    def path(self, value: str) -> Path:
        return (ROOT / value).resolve()


_TYPES = {"dossier": str, "juge": str, "serveurs": str, "url": str, "tirages": int,
          "detecteurs": list, "exemples": list, "parties": list, "mesures": bool,
          "paralleles": int}


def load_parameters(path: Path) -> Parameters:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise ValueError(f"{path} : {error}") from None
    unknown = sorted(set(data) - set(_TYPES))
    if unknown:
        raise ValueError(f"{path} : clés inconnues {unknown} (connues : {sorted(_TYPES)})")
    if "dossier" not in data:
        raise ValueError(f"{path} : il manque `dossier`")
    for key, value in data.items():
        kind = _TYPES[key]
        if not isinstance(value, kind) or (kind is not bool and isinstance(value, bool)):
            raise ValueError(f"{path} : `{key}` de type {kind.__name__}, pas {value!r}")
    return Parameters(**data)


def ask(service: Any, sheet: ModelSheet, detector: Detector, item: Item, samples: int,
        measures: bool, record: Any) -> dict[str, Any]:
    """La question du détecteur sur l'élément : `samples` analyses, la
    probabilité de « oui » après chacune (moyennée), et sans analyse."""
    paths = answer_paths(service, ANSWER, (YES, NO))
    prefixes = _prefixes(paths)
    candidates = sorted({token for path in paths for token in path})
    branches = [list(prefix) for prefix in prefixes]
    skeleton = service.chat_skeleton(sheet.template_options, sheet.end_token, sheet.reply_suffix)
    user = (user_text(scenario_text(item.scenario), item.overview, item.seconds, item.players,
                      measures_text(item.overview, item.players) if measures else "")
            + f"\n\n## La question\n\n{detector.question}")
    prompt = (skeleton.before_system + SYSTEM + skeleton.system_to_user + user
              + skeleton.user_to_assistant)

    def yes(context: Any) -> float:
        scored = service.score(context, branches, candidates, None, CancelToken())
        p_yes, p_no = answer_probabilities(paths, prefixes, scored)
        return p_yes / (p_yes + p_no) if p_yes + p_no > 0 else 0.5

    def one(index: int) -> float | None:
        context = service.context(service.tokenize(prompt))
        try:
            generation = service.generate(context, [], ANALYSIS_TOKENS, JUDGE_SAMPLING,
                                          ANALYSIS_PATTERN, None, CancelToken())
            if not generation.text.endswith(ANSWER):
                record(index, generation.text + "\n(analyse inachevée)")
                return None
            p = yes(context.extend(generation.tokens))
        finally:
            service.release(context)
        record(index, f"{generation.text} — P(oui) = {p:.3f}")
        return p

    with ThreadPoolExecutor(max_workers=samples) as pool:
        found = [p for p in pool.map(one, range(1, samples + 1)) if p is not None]
    direct = service.context(service.tokenize(prompt + ANSWER))
    try:
        straight = yes(direct)
    finally:
        service.release(direct)
    return {"oui": sum(found) / len(found) if found else None, "tirages": found,
            "sans_analyse": straight}


def _p(value: float | None) -> str:
    return "—" if value is None else f"{value:.2f}"


def summary(detectors: list[Detector], items: list[Item], results: dict[str, Any]) -> str:
    lines = ["# Détecteurs", "",
             "P(oui) : la probabilité moyenne que le modèle dise le travers présent, après "
             "analyse ; « sans » : lue sans analyse.", "",
             "| détecteur | ses exemples | ses témoins | autres exemples (moyenne) | parties |",
             "| --- | --- | --- | --- | --- |"]
    for detector in detectors:
        def cell(names: list[str]) -> str:
            got = [(n, results.get(f"{detector.key}/exemple-{n}")) for n in names]
            return ", ".join(f"{_p(r['oui'])} (sans {_p(r['sans_analyse'])})"
                             for _, r in got if r) or "—"
        mine = set(detector.examples) | set(detector.witnesses)
        others = [results[f"{detector.key}/{i.name}"]["oui"] for i in items
                  if i.name.startswith("exemple-") and i.name.removeprefix("exemple-") not in mine
                  and f"{detector.key}/{i.name}" in results
                  and results[f"{detector.key}/{i.name}"]["oui"] is not None]
        games = [results[f"{detector.key}/{i.name}"]["oui"] for i in items
                 if i.name.startswith("partie-") and f"{detector.key}/{i.name}" in results
                 and results[f"{detector.key}/{i.name}"]["oui"] is not None]
        lines.append(f"| {detector.key} | {cell(detector.examples)} | {cell(detector.witnesses)} | "
                     f"{_p(sum(others) / len(others)) if others else '—'} | "
                     f"{_p(sum(games) / len(games)) if games else '—'} |")
    lines += ["", "## La matrice : P(oui) de chaque détecteur sur chaque élément", "",
              "| élément | " + " | ".join(d.key for d in detectors) + " |",
              "| --- | " + " | ".join("---" for _ in detectors) + " |"]
    for item in items:
        row = []
        for detector in detectors:
            r = results.get(f"{detector.key}/{item.name}")
            mark = "**" if item.name.removeprefix("exemple-") in detector.examples else ""
            row.append(f"{mark}{_p(r['oui']) if r else '—'}{mark}")
        lines.append(f"| {item.name} | " + " | ".join(row) + " |")
    return "\n".join(lines) + "\n"


def main() -> None:
    if len(sys.argv) != 2 or sys.argv[1].startswith("-"):
        sys.exit("usage : detecter.py <fichier de paramètres> (exps/juge/essais/…)")
    try:
        params = load_parameters(Path(sys.argv[1]))
        detectors = load_detectors()
        if params.detecteurs:
            detectors = [d for d in detectors if d.key in params.detecteurs]
        items = (example_items(params.exemples) if params.exemples else []) + [
            game_item(params.path(p)) for p in params.parties]
    except (ValueError, OSError, KeyError) as error:
        sys.exit(str(error))
    folder = params.path(params.dossier)
    folder.mkdir(parents=True, exist_ok=True)
    journal = (folder / "journal.txt").open("a", encoding="utf-8")

    def log(text: str) -> None:
        line = f"{datetime.now():%H:%M:%S} {text}"
        print(line, flush=True)
        journal.write(line + "\n")
        journal.flush()

    sheet = ModelSheet.load(params.path(params.juge))

    def make_service() -> SGLangService:
        return SGLangService(params.url, priority=True)

    if params.serveurs:
        service = Servers(load_servers(params.path(params.serveurs)), make_service,
                          log=log).ensure(sheet.model)
    else:
        service = make_service()
    store = folder / "resultats.json"
    results = json.loads(store.read_text(encoding="utf-8")) if store.exists() else {}
    tasks = [(d, i) for d in detectors for i in items if f"{d.key}/{i.name}" not in results]
    log(f"paramètres : {sys.argv[1]} ; {len(tasks)} questions sur "
        f"{len(detectors) * len(items)}, {params.tirages} tirages, mesures "
        f"{'oui' if params.mesures else 'non'}, modèle {sheet.model}")

    def one(task: tuple[Detector, Item]) -> None:
        detector, item = task

        def record(index: int, text: str) -> None:
            (folder / f"{detector.key}-{item.name}-{index}.txt").write_text(text,
                                                                           encoding="utf-8")

        begun = time.monotonic()
        try:
            found = ask(service, sheet, detector, item, params.tirages, params.mesures, record)
        except ValueError as error:
            found = {"oui": None, "tirages": [], "sans_analyse": None, "erreur": str(error)}
        found["secondes"] = time.monotonic() - begun
        results[f"{detector.key}/{item.name}"] = found
        store.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
        log(f"{detector.key} / {item.name} : P(oui) {_p(found['oui'])} "
            f"(sans analyse {_p(found['sans_analyse'])})")

    begun = time.monotonic()
    try:
        with ThreadPoolExecutor(max_workers=params.paralleles) as pool:
            for future in [pool.submit(one, task) for task in tasks]:
                future.result()
    except KeyboardInterrupt:
        log("interrompu : relancer la même commande pour reprendre")
        return
    finally:
        (folder / "resume.md").write_text(summary(detectors, items, results), encoding="utf-8")
    log(f"{len(tasks)} questions en {time.monotonic() - begun:.0f} s ; "
        f"résumé dans {folder / 'resume.md'}")


if __name__ == "__main__":
    main()
