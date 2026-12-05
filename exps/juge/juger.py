"""Fait juger les exemples de `exps/juge/exemples/` et une sélection de
parties enregistrées par une version du juge (conception 9.3), et met ses
notes en regard de ce qu'on attend : pour comparer des juges à la main
(Benjamin, 4 décembre).

Usage, depuis la racine du dépôt : un seul argument, le fichier des
paramètres de l'essai, dans `exps/juge/essais/` (commité) :

    uv run python exps/juge/juger.py exps/juge/essais/actuel.toml

Le fichier (TOML), chemins depuis la racine du dépôt, une clé inconnue
arrête tout : `dossier` (obligatoire, dans `exps/juge/resultats/`, non
commité), `juge` (la fiche du modèle qui juge), `serveurs` (le script lance
alors lui-même le serveur du juge, comme l'optimiseur), `url`, `rapports`
(par partie), `reflexion` (tokens de réflexion avant chaque rapport ; 0 :
sans), `effort` (le niveau de réflexion de Qwen3.8 : `xhigh`, `medium` ou
`low`), `tirage_rapport` (le tirage des rapports, une table `temperature`,
`top_k`, `top_p` ; celui du juge de l'optimisation par défaut), `exemples`
(des motifs de noms de `exemples/`, tous par défaut), `parties` (des
enregistrements de parties, `.json.gz`), `paralleles`, `variante` (une
variante du juge, dans `variantes/` : `criteres`, une table qui récrit le
texte de critères par clé ; `points`, des points à vérifier ajoutés après
les critères ; `mesures`, des mesures calculées sur la partie dans le
message du juge, `jidar.optimisation.mesures`).

Dans le dossier : chaque essai du juge (`<élément>-juge-N.txt` : la
réflexion, le rapport, les notes), `resultats.json`, `resume.md` (pour chaque
exemple, les notes des critères visés et leurs bornes ; pour chaque partie,
l'ancienne et la nouvelle note) et `journal.txt`. Interrompu, il reprend :
les éléments déjà jugés ne le sont pas de nouveau.
"""

import json
import sys
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from jidar.inference import Sampling, SGLangService
from jidar.optimisation.boucle import JUDGE_SAMPLING, JUDGE_TOKENS, warnings_to_file
from jidar.optimisation.criteres import AXES, CRITERIA, KEYS
from jidar.optimisation.juge import OVERALL_KEY, Verdict, judge, system_text
from jidar.optimisation.serveurs import Servers, load_servers
from jidar.participants.llm import DATA_DIR, ModelSheet
from jidar.participants.llm.sheet import scenario_text
from jidar.recording import read as read_recording
from jidar.recording import recorded_overview

HERE = Path(__file__).resolve().parent
#: La racine du dépôt : les chemins du fichier de paramètres en partent.
ROOT = HERE.parents[1]
EXAMPLES = HERE / "exemples"


@dataclass
class Parameters:
    """Les paramètres d'un essai, lus dans son fichier (`load_parameters`)."""

    #: le dossier des résultats (seul paramètre obligatoire)
    dossier: str
    #: la fiche du modèle qui juge
    juge: str = "data/modeles/qwen3.8-27b-int4.toml"
    #: les serveurs que le script lance lui-même (exps/optimisation/serveurs.toml)
    serveurs: str | None = None
    #: l'adresse du serveur
    url: str = "http://localhost:30000"
    #: rapports du juge par élément, dont il moyenne les notes
    rapports: int = 10
    #: tokens de réflexion avant chaque rapport (0 : sans réflexion)
    reflexion: int = 0
    #: le niveau de réflexion de Qwen3.8 (`juge.EFFORTS`)
    effort: str = "xhigh"
    #: le tirage des rapports : `temperature`, `top_k`, `top_p` (celui du juge
    #: de l'optimisation, `JUDGE_SAMPLING`, par défaut)
    tirage_rapport: dict[str, Any] = field(default_factory=dict)

    def report_sampling(self) -> Sampling:
        return replace(JUDGE_SAMPLING, **self.tirage_rapport)
    #: motifs de noms des exemples à juger (sans `.toml`)
    exemples: list[str] = field(default_factory=lambda: ["*"])
    #: enregistrements de parties à juger
    parties: list[str] = field(default_factory=list)
    #: éléments jugés en même temps
    paralleles: int = 6
    #: une variante du juge (exps/juge/variantes/…)
    variante: str | None = None

    def path(self, value: str) -> Path:
        return (ROOT / value).resolve()


_TYPES = {"dossier": str, "juge": str, "serveurs": str, "url": str, "rapports": int,
          "reflexion": int, "effort": str, "tirage_rapport": dict, "exemples": list,
          "parties": list, "paralleles": int, "variante": str}


def load_parameters(path: Path) -> Parameters:
    """Les paramètres d'un essai ; `ValueError` pour une clé inconnue,
    manquante ou d'un mauvais type."""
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
        if not isinstance(value, _TYPES[key]) or isinstance(value, bool):
            raise ValueError(f"{path} : `{key}` de type {_TYPES[key].__name__}, pas {value!r}")
    unknown = sorted(set(data.get("tirage_rapport", {})) - {"temperature", "top_k", "top_p"})
    if unknown:
        raise ValueError(f"{path} : `tirage_rapport` : clés inconnues {unknown}")
    for key in ("exemples", "parties"):
        if not all(isinstance(item, str) for item in data.get(key, [])):
            raise ValueError(f"{path} : `{key}` est une liste de textes")
    return Parameters(**data)


@dataclass
class Variant:
    """Une variante du juge (`load_variant`) : son message système, et s'il
    lit des mesures calculées sur la partie."""

    system: str
    measures: bool = False


def load_variant(path: Path | None) -> Variant:
    """La variante du fichier `path` (le juge de l'optimisation si None) ;
    `ValueError` pour une clé ou un critère inconnus."""
    if path is None:
        return Variant(system_text())
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    unknown = sorted(set(data) - {"criteres", "points", "mesures"})
    if unknown:
        raise ValueError(f"{path} : clés inconnues {unknown}")
    texts = data.get("criteres", {})
    if set(texts) - set(KEYS):
        raise ValueError(f"{path} : critères inconnus {sorted(set(texts) - set(KEYS))}")
    return Variant(system_text(texts, data.get("points", "")), bool(data.get("mesures", False)))


@dataclass
class Item:
    """Un élément à juger : un exemple, ou une partie enregistrée."""

    name: str
    scenario: Path
    players: list[str]
    seconds: float
    overview: str
    #: les bornes attendues des notes (un exemple), critère -> [min, max]
    bounds: dict[str, list[float]] = field(default_factory=dict)
    temoin: bool = False
    #: l'ancienne impression (une partie, telle que l'optimisation l'a jugée)
    before: float | None = None


def example_items(patterns: list[str]) -> list[Item]:
    """Les exemples dont le nom suit l'un des motifs, dans l'ordre des noms."""
    paths = sorted({p for pattern in patterns for p in EXAMPLES.glob(f"{pattern}.toml")})
    if not paths:
        raise ValueError(f"aucun exemple ne suit {patterns}")
    items = []
    for path in paths:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        items.append(Item(f"exemple-{path.stem}",
                          DATA_DIR / "scenarios" / f"{data['scenario']}.md", data["joueurs"],
                          float(data["secondes"]), data["transcript"].strip(),
                          data["bornes"], data.get("temoin", False)))
    return items


def game_item(path: Path) -> Item:
    """Une partie enregistrée, avec l'impression que lui a donnée son
    optimisation (dans l'évaluation de son candidat) si on la trouve."""
    meta = read_recording(path)["meta"]
    candidate = path.parent.parent
    stem = path.name.removesuffix(".json.gz")
    return Item(f"partie-{candidate.name}-{stem}", DATA_DIR / "scenarios" / meta["scenario"],
                list(meta["joueurs"]), float(meta.get("duree_atteinte", meta["duree"])),
                recorded_overview(path), before=_before(candidate, stem))


def _before(candidate: Path, stem: str) -> float | None:
    """L'impression d'une partie dans l'évaluation de son candidat : ses
    parties y sont dans l'ordre des séries (« -sN » pour la série N)."""
    try:
        data = json.loads((candidate / "evaluation.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    games = data["parties"] if isinstance(data, dict) else data
    seen: dict[str, int] = {}
    for game in games:
        key = game["scenario"].removesuffix(".md") + "-" + "-".join(
            p.lower().replace("é", "e") for p in game["joueurs"])
        index = seen.get(key, 0)
        seen[key] = index + 1
        if (key if index == 0 else f"{key}-s{index}") == stem:
            return game["verdict"].get("impression")
    return None


def within(verdict: Verdict, key: str, bounds: list[float]) -> bool:
    note = verdict.overall if key == OVERALL_KEY else verdict.scores.get(key)
    return note is not None and bounds[0] <= note <= bounds[1]


def _note(verdict: Verdict, key: str) -> str:
    note = verdict.overall if key == OVERALL_KEY else verdict.scores.get(key)
    return "NA" if note is None else f"{note:.2f}"


def summary(items: list[Item], results: dict[str, dict[str, Any]], title: str) -> str:
    """Le résumé : les exemples (notes visées, bornes), puis les parties."""
    lines = [f"# {title}", ""]
    examples = [i for i in items if i.bounds and i.name in results]
    if examples:
        held = sum(all(within(Verdict.from_json(results[i.name]["verdict"]), k, b)
                       for k, b in i.bounds.items()) for i in examples)
        lines += [f"## Exemples : {held} sur {len(examples)} dans les bornes", "",
                  "| exemple | témoin | notes visées (bornes) | impression | durée |",
                  "| --- | --- | --- | --- | --- |"]
        for item in examples:
            verdict = Verdict.from_json(results[item.name]["verdict"])
            if verdict.error:
                lines.append(f"| {item.name} | | erreur : {verdict.error} | | |")
                continue
            notes = ", ".join(
                f"{k} {_note(verdict, k)} [{b[0]}–{b[1]}]"
                f"{'' if within(verdict, k, b) else ' ✗'}" for k, b in item.bounds.items())
            lines.append(f"| {item.name.removeprefix('exemple-')} | "
                         f"{'oui' if item.temoin else ''} | {notes} | "
                         f"{_note(verdict, OVERALL_KEY)} | "
                         f"{results[item.name]['secondes']:.0f} s |")
        lines.append("")
    games = [i for i in items if not i.bounds and i.name in results]
    if games:
        axes = list(AXES)
        lines += ["## Parties", "",
                  "| partie | avant | impression | " + " | ".join(axes) + " | durée |",
                  "| --- | --- | --- | " + " | ".join("---" for _ in axes) + " | --- |"]
        for item in games:
            verdict = Verdict.from_json(results[item.name]["verdict"])
            if verdict.error:
                lines.append(f"| {item.name} | | erreur : {verdict.error} |")
                continue
            means = []
            for axis in axes:
                values = [verdict.scores[c.key] for c in CRITERIA
                          if c.axis == axis and verdict.scores.get(c.key) is not None]
                means.append(f"{sum(values) / len(values):.2f}" if values else "NA")
            before = "" if item.before is None else f"{item.before:.2f}"
            lines.append(f"| {item.name.removeprefix('partie-')} | {before} | "
                         f"{_note(verdict, OVERALL_KEY)} | " + " | ".join(means)
                         + f" | {results[item.name]['secondes']:.0f} s |")
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    if len(sys.argv) != 2 or sys.argv[1].startswith("-"):
        sys.exit("usage : juger.py <fichier de paramètres de l'essai> (exps/juge/essais/…)")
    try:
        params = load_parameters(Path(sys.argv[1]))
        variant = load_variant(params.path(params.variante) if params.variante else None)
        items = (example_items(params.exemples) if params.exemples else []) + [
            game_item(params.path(p)) for p in params.parties]
    except (ValueError, OSError, KeyError) as error:
        sys.exit(str(error))
    folder = params.path(params.dossier)
    folder.mkdir(parents=True, exist_ok=True)
    warnings_to_file(folder / "avertissements.log")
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
        servers = Servers(load_servers(params.path(params.serveurs)), make_service, log=log)
        service = servers.ensure(sheet.model)
    else:
        service = make_service()
        served = service.server_info().get("model_path", "?")
        if served != sheet.model:
            sys.exit(f"le serveur sert {served}, pas {sheet.model} : lancer le bon serveur, "
                     f"ou `serveurs`")
    store = folder / "resultats.json"
    results = json.loads(store.read_text(encoding="utf-8")) if store.exists() else {}
    pending = [item for item in items if item.name not in results]
    log(f"paramètres : {sys.argv[1]} ; {len(pending)} éléments à juger sur {len(items)}, "
        f"{params.rapports} rapports ({params.report_sampling()}), "
        f"réflexion {params.reflexion} tokens ({params.effort}), "
        f"variante {params.variante or 'aucune'}, juge {sheet.model}")

    def one(item: Item) -> None:
        count = 0

        def record(text: str) -> None:
            nonlocal count
            count += 1
            (folder / f"{item.name}-juge-{count}.txt").write_text(text, encoding="utf-8")

        begun = time.monotonic()
        try:
            verdict = judge(service, sheet, scenario_text(item.scenario), item.overview,
                            item.seconds, item.players, sampling=params.report_sampling(),
                            tokens=JUDGE_TOKENS, reports=params.rapports, record=record,
                            thinking=params.reflexion, effort=params.effort,
                            system=variant.system, measures=variant.measures)
        except ValueError as error:
            verdict = Verdict(error=str(error))
        spent = time.monotonic() - begun
        results[item.name] = {"verdict": verdict.to_json(), "secondes": spent}
        store.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
        log(f"{item.name} : impression {_note(verdict, OVERALL_KEY)} ({spent:.0f} s)"
            + (f" — {verdict.error}" if verdict.error else ""))

    begun = time.monotonic()
    try:
        with ThreadPoolExecutor(max_workers=params.paralleles) as pool:
            for future in [pool.submit(one, item) for item in pending]:
                future.result()
    except KeyboardInterrupt:
        log("interrompu : relancer la même commande pour reprendre")
        return
    finally:
        (folder / "resume.md").write_text(
            summary(items, results, f"Juge : {Path(sys.argv[1]).name}"), encoding="utf-8")
    log(f"{len(pending)} éléments jugés en {time.monotonic() - begun:.0f} s ; "
        f"résumé dans {folder / 'resume.md'}")


if __name__ == "__main__":
    main()
