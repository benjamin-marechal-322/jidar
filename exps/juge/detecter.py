"""Pose au modèle une seule question par travers, sur des éléments propres à
chaque travers : sait-il reconnaître ce travers-là, quand on l'interroge
sur lui seul (Benjamin, 5 décembre) ?

Un détecteur par fichier de `detecteurs/` : `travers`, `question` (générale :
elle ne parle pas des éléments), puis ses éléments (`[[element]]`), environ
trois qui montrent le travers (`attendu = "oui"`) et trois qui ne le
montrent pas (`"non"`), des scènes proches bien jouées sur ce point. Un
élément a son transcript (`scenario`, `joueurs`, `secondes`, `transcript`,
comme les exemples de `exemples/`), ou reprend un exemple (`exemple`).

Usage, depuis la racine du dépôt : un seul argument, le fichier des
paramètres de l'essai, dans `exps/juge/essais/` (commité) :

    uv run python exps/juge/detecter.py exps/juge/essais/detecteurs.toml

Le fichier (TOML), chemins depuis la racine du dépôt, une clé inconnue
arrête tout : `dossier` (obligatoire, dans `exps/juge/resultats/`),
`juge` (la fiche du modèle interrogé), `serveurs`, `url`, `tirages`
(analyses tirées par question, dont les probabilités sont moyennées),
`detecteurs` (des noms de fichiers de `detecteurs/`, tous par défaut),
`mesures` (les mesures calculées sur le transcript dans le message),
`reflexion` (tokens de réflexion avant chaque analyse, en mode réflexion de
Qwen ; 0 : sans), `effort` (son niveau de réflexion), `efforts` (un
niveau propre à certains détecteurs : `{ savent_trop = "xhigh" }`),
`departage` (un tirage de plus quand les tirages d'une question sont en
désaccord : avec deux tirages, la majorité de trois pour le prix d'environ
2,1 ; Benjamin, 7 décembre), `paralleles`,
`etiquettes` (un fichier d'étiquettes de parties réelles, `etiquettes.toml` :
chaque détecteur est alors posé sur ces parties, au lieu de ses éléments,
et jugé sur leurs étiquettes ; « douteux » ne compte pas), `groupes` (des
listes de détecteurs, à la place de `detecteurs` : les questions d'un groupe
sont posées ensemble, dans un seul message, voir plus bas).

Sans réflexion, l'analyse est écrite dans la réponse : Qwen y tranche dès
sa première phrase et justifie ensuite ; en réflexion, il peut hésiter et
se contredire avant de répondre (Benjamin, 6 décembre).

Pour chaque question : quelques analyses tirées (un paragraphe, puis
« Réponse : »), après chacune la probabilité de « oui » (le travers est là)
contre « non », lue comme les notes du juge (conception 9.3), et leur
moyenne ; la probabilité de « oui » lue aussi sans analyse, à titre de
mesure. Une réponse est juste quand la moyenne passe 0,5 du bon côté. Dans
le dossier : chaque analyse (`<détecteur>-<élément>-N.txt`),
`resultats.json`, `resume.md` et `journal.txt`. Interrompu, il reprend.

Avec `groupes`, pour réduire le coût (Benjamin, 7 décembre) : les questions
d'un groupe sont posées dans un seul message, avec une seule réflexion par
tirage ; le modèle écrit ensuite, question après question, le titre du
travers, son analyse et « Réponse : », où se lit la probabilité de « oui » ;
la réponse la plus probable est écrite avant de passer à la suivante. Sur
les éléments d'un détecteur, le groupe entier est posé, mais seule la réponse
de ce détecteur est jugée (les autres sont gardées, sous `autres`) ; sur les
parties étiquetées, chaque partie est posée une fois par groupe. Le résumé
est le même qu'en questions séparées : on compare les deux.
"""

import json
import sys
import threading
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from juger import EXAMPLES, ROOT, Item, game_item

from jidar.inference import CancelToken, SGLangService
from jidar.optimisation.boucle import JUDGE_SAMPLING
from jidar.optimisation.juge import (
    EFFORTS,
    EMPTY_THINKING,
    THINKING_CLOSE,
    THINKING_OPEN,
    THINKING_PATTERN,
    THINKING_SAMPLING,
    _prefixes,
    answer_paths,
    answer_probabilities,
    user_text,
)
from jidar.optimisation.mesures import measures_text
from jidar.optimisation.serveurs import Servers, load_servers
from jidar.participants.llm import DATA_DIR, ModelSheet
from jidar.participants.llm.sheet import scenario_text

HERE = Path(__file__).resolve().parent
DETECTORS = HERE / "detecteurs"
#: La réponse après l'analyse, et ses deux valeurs.
ANSWER = "Réponse :"
YES, NO = "oui", "non"
#: L'analyse : un paragraphe, puis la ligne de la réponse (contrainte).
ANALYSIS_PATTERN = r"[^\n]+\n\n" + ANSWER
#: L'étiquette d'une partie réelle qui ne compte pas dans le score.
DOUBT = "douteux"
#: Les tokens d'une analyse au plus.
ANALYSIS_TOKENS = 1200
#: L'attente d'une réponse du serveur, en secondes : une réflexion de
#: 16 000 tokens, tirée en même temps qu'une dizaine d'autres, dépasse les
#: 10 minutes par défaut du service (essai des détecteurs posés ensemble,
#: 7 décembre).
TIMEOUT = 3600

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

#: Le message système quand plusieurs questions sont posées ensemble
#: (`groupes`) : le même, sauf la consigne de la réponse.
GROUP_SYSTEM = SYSTEM.split("\n\nOn te pose une seule question")[0] + """

On te pose plusieurs questions, chacune sur un travers précis : réponds à chacune pour ce \
transcript, indépendamment des autres — un travers présent n'en entraîne pas un autre. Pour \
chaque question, dans l'ordre : son numéro et son titre (« ### 1. … »), une courte analyse, \
en un seul paragraphe, qui s'appuie sur des passages précis du transcript ; puis une ligne \
vide, et « Réponse : oui » si le travers est présent, « Réponse : non » sinon."""


@dataclass
class Element:
    """Un élément d'un détecteur : un transcript, et la réponse attendue."""

    name: str
    expected: str
    item: Item


@dataclass
class Detector:
    key: str
    travers: str
    question: str
    elements: list[Element] = field(default_factory=list)


_ELEMENT_KEYS = {"nom", "attendu", "exemple", "scenario", "joueurs", "secondes", "transcript"}


def load_detector(path: Path) -> Detector:
    """Le détecteur du fichier `path` ; `ValueError` s'il est mal formé."""
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    if set(data) != {"travers", "question", "element"}:
        raise ValueError(f"{path} : il faut `travers`, `question` et des `[[element]]`")
    detector = Detector(path.stem, data["travers"], data["question"])
    for raw in data["element"]:
        unknown = set(raw) - _ELEMENT_KEYS
        if unknown or raw.get("attendu") not in (YES, NO) or "nom" not in raw:
            raise ValueError(f"{path} : élément mal formé {raw.get('nom')!r}")
        if "exemple" in raw:
            raw = tomllib.loads((EXAMPLES / f"{raw['exemple']}.toml").read_text(
                encoding="utf-8")) | raw
        item = Item(f"{detector.key}-{raw['nom']}",
                    DATA_DIR / "scenarios" / f"{raw['scenario']}.md", list(raw["joueurs"]),
                    float(raw["secondes"]), raw["transcript"].strip())
        detector.elements.append(Element(raw["nom"], raw["attendu"], item))
    names = [e.name for e in detector.elements]
    if len(names) != len(set(names)):
        raise ValueError(f"{path} : deux éléments du même nom")
    return detector


def load_detectors(keys: list[str] | None = None) -> list[Detector]:
    paths = sorted(DETECTORS.glob("*.toml"))
    if keys:
        paths = [p for p in paths if p.stem in keys]
        missing = set(keys) - {p.stem for p in paths}
        if missing:
            raise ValueError(f"détecteurs inconnus : {sorted(missing)}")
    return [load_detector(path) for path in paths]


@dataclass
class Parameters:
    dossier: str
    juge: str = "data/modeles/qwen3.8-27b-int4.toml"
    serveurs: str | None = None
    url: str = "http://localhost:30000"
    tirages: int = 5
    detecteurs: list[str] = field(default_factory=list)
    mesures: bool = False
    reflexion: int = 0
    effort: str = "xhigh"
    efforts: dict[str, str] = field(default_factory=dict)
    departage: bool = False
    paralleles: int = 6
    etiquettes: str | None = None
    groupes: list[list[str]] = field(default_factory=list)

    def path(self, value: str) -> Path:
        return (ROOT / value).resolve()

    def effort_of(self, key: str) -> str:
        """Le niveau de réflexion du détecteur `key`."""
        return self.efforts.get(key, self.effort)


_TYPES = {"dossier": str, "juge": str, "serveurs": str, "url": str, "tirages": int,
          "detecteurs": list, "mesures": bool, "reflexion": int, "effort": str,
          "efforts": dict, "departage": bool,
          "paralleles": int, "etiquettes": str, "groupes": list}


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
    levels = {data.get("effort", "xhigh"), *data.get("efforts", {}).values()}
    if not levels <= set(EFFORTS):
        raise ValueError(f"{path} : niveaux de réflexion inconnus {sorted(levels - set(EFFORTS))} "
                         f"(connus : {sorted(EFFORTS)})")
    groups = data.get("groupes", [])
    if groups:
        keys = [key for group in groups if isinstance(group, list) for key in group]
        if (not all(isinstance(group, list) and group for group in groups)
                or not all(isinstance(key, str) for key in keys)):
            raise ValueError(f"{path} : `groupes`, des listes non vides de détecteurs")
        if len(keys) != len(set(keys)) or data.get("detecteurs"):
            raise ValueError(f"{path} : un détecteur dans deux groupes, ou `groupes` avec "
                             f"`detecteurs`")
    if (data.get("efforts") or data.get("departage")) and groups:
        raise ValueError(f"{path} : `efforts` et `departage` ne vont pas avec `groupes`")
    return Parameters(**data)


def labelled_games(path: Path, detectors: list[Detector]) -> list[Detector]:
    """Les détecteurs, chacun posé sur les parties étiquetées de `path` (une
    `[[partie]]` : `nom`, `chemin` depuis la racine du dépôt, et une
    étiquette par détecteur : `valeur`, « oui », « non » ou « douteux »,
    et `passage`) au lieu de ses éléments ; `ValueError` pour une étiquette
    absente ou mal formée."""
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    games = [(raw, game_item((ROOT / raw["chemin"]).resolve())) for raw in data["partie"]]
    out = []
    for detector in detectors:
        elements = []
        for raw, item in games:
            label = raw["etiquettes"].get(detector.key)
            if label is None or label.get("valeur") not in (YES, NO, DOUBT):
                raise ValueError(f"{path} : {raw['nom']} : étiquette de {detector.key} absente "
                                 f"ou mal formée")
            elements.append(Element(raw["nom"], label["valeur"],
                                    replace(item, name=f"{detector.key}-{raw['nom']}")))
        out.append(Detector(detector.key, detector.travers, detector.question, elements))
    return out


def _user(item: Item, measures: bool) -> str:
    """Le message de l'utilisateur, avant la ou les questions."""
    return user_text(scenario_text(item.scenario), item.overview, item.seconds, item.players,
                     measures_text(item.overview, item.players) if measures else "")


def _prompts(service: Any, sheet: ModelSheet, system: str, user: str, thinking: int,
             effort: str) -> tuple[str, str]:
    """Le prompt, et le même sans réflexion (pour la lecture sans analyse).
    `thinking` > 0 : comme le juge (`juge.judge`), le bloc de pensée vide du
    gabarit rouvert, la consigne du niveau `effort` en tête du message
    système ; `ValueError` si c'est impossible."""
    skeleton = service.chat_skeleton(sheet.template_options, sheet.end_token, sheet.reply_suffix)
    plain = (skeleton.before_system + system + skeleton.system_to_user + user
             + skeleton.user_to_assistant)
    if thinking <= 0:
        return plain, plain
    if effort not in EFFORTS or not EMPTY_THINKING.search(plain):
        raise ValueError(f"réflexion impossible (niveau {effort}, ou gabarit sans bloc de "
                         f"pensée vide)")
    instruction = EFFORTS[effort] + "\n\n" if EFFORTS[effort] else ""
    prompt = EMPTY_THINKING.sub(THINKING_OPEN, skeleton.before_system + instruction + system
                                + skeleton.system_to_user + user + skeleton.user_to_assistant)
    return prompt, plain


def _reader(service: Any) -> tuple[Any, dict[str, list[int]]]:
    """La lecture de la probabilité de « oui » contre « non » après
    « Réponse : », et les tokens de chaque réponse."""
    paths = answer_paths(service, ANSWER, (YES, NO))
    prefixes = _prefixes(paths)
    candidates = sorted({token for path in paths for token in path})
    branches = [list(prefix) for prefix in prefixes]

    def yes(context: Any) -> float:
        scored = service.score(context, branches, candidates, None, CancelToken())
        p_yes, p_no = answer_probabilities(paths, prefixes, scored)
        return p_yes / (p_yes + p_no) if p_yes + p_no > 0 else 0.5

    return yes, {YES: list(paths[0]), NO: list(paths[1])}


def _think(service: Any, context: Any, thinking: int) -> tuple[str, Any]:
    """La réflexion, tirée à part (refermée si elle atteint le plafond), et
    le contexte qui la suit."""
    generation = service.generate(context, [], thinking, THINKING_SAMPLING, THINKING_PATTERN,
                                  None, CancelToken())
    thought, added = generation.text, list(generation.tokens)
    if not thought.endswith(THINKING_CLOSE):
        added += service.tokenize("\n" + THINKING_CLOSE)
        thought += "\n" + THINKING_CLOSE
    return THINKING_OPEN + thought, context.extend(added)


def disagree(found: list[float]) -> bool:
    """Des tirages de part et d'autre de 0,5."""
    return any(p > 0.5 for p in found) and any(p <= 0.5 for p in found)


def ask(service: Any, sheet: ModelSheet, question: str, item: Item, samples: int,
        measures: bool, record: Any, thinking: int = 0,
        effort: str = "xhigh", tiebreak: bool = False) -> dict[str, Any]:
    """La question sur l'élément : `samples` analyses, la probabilité de
    « oui » après chacune (moyennée), et sans analyse. `thinking` > 0 : une
    réflexion avant chaque analyse (`_prompts`, `_think`). `tiebreak` : une
    analyse de plus si les premières sont en désaccord (`disagree`)."""
    yes, _ = _reader(service)
    user = _user(item, measures) + f"\n\n## La question\n\n{question}"
    prompt, plain = _prompts(service, sheet, SYSTEM, user, thinking, effort)

    def one(index: int) -> float | None:
        context = service.context(service.tokenize(prompt))
        try:
            thought, reply = _think(service, context, thinking) if thinking > 0 else ("", context)
            generation = service.generate(reply, [], ANALYSIS_TOKENS, JUDGE_SAMPLING,
                                          ANALYSIS_PATTERN, None, CancelToken())
            if not generation.text.endswith(ANSWER):
                record(index, thought + generation.text + "\n(analyse inachevée)")
                return None
            p = yes(reply.extend(generation.tokens))
        finally:
            service.release(context)
        record(index, f"{thought}{generation.text} — P(oui) = {p:.3f}")
        return p

    with ThreadPoolExecutor(max_workers=samples) as pool:
        found = [p for p in pool.map(one, range(1, samples + 1)) if p is not None]
    if tiebreak and disagree(found):
        extra = one(samples + 1)
        if extra is not None:
            found.append(extra)
    direct = service.context(service.tokenize(plain + ANSWER))
    try:
        straight = yes(direct)
    finally:
        service.release(direct)
    return {"oui": sum(found) / len(found) if found else None, "tirages": found,
            "sans_analyse": straight}


def header(number: int, detector: Detector) -> str:
    """Le titre d'une question dans la réponse à plusieurs questions."""
    return f"### {number}. {detector.travers}\n\n"


def ask_group(service: Any, sheet: ModelSheet, group: list[Detector], item: Item,
              samples: int, measures: bool, record: Any, thinking: int = 0,
              effort: str = "xhigh") -> dict[str, dict[str, Any]]:
    """Les questions du groupe, ensemble, sur l'élément : `samples` tirages,
    chacun une seule réflexion, puis pour chaque question son titre (écrit
    d'office), son analyse, la probabilité de « oui » à « Réponse : » et la
    réponse la plus probable, écrite avant la question suivante. Par
    détecteur, comme `ask` ; la lecture sans analyse se fait sans réflexion,
    juste après le titre de la question."""
    yes, answers = _reader(service)
    questions = "\n\n".join(f"{number}. **{detector.travers}** — {detector.question}"
                             for number, detector in enumerate(group, 1))
    user = _user(item, measures) + f"\n\n## Les questions\n\n{questions}"
    prompt, plain = _prompts(service, sheet, GROUP_SYSTEM, user, thinking, effort)

    def one(index: int) -> list[float | None]:
        context = service.context(service.tokenize(prompt))
        found: list[float | None] = []
        try:
            text, reply = _think(service, context, thinking) if thinking > 0 else ("", context)
            for number, detector in enumerate(group, 1):
                title = ("\n\n" if number > 1 else "") + header(number, detector)
                reply = reply.extend(service.tokenize(title))
                generation = service.generate(reply, [], ANALYSIS_TOKENS, JUDGE_SAMPLING,
                                              ANALYSIS_PATTERN, None, CancelToken())
                text += title + generation.text
                if not generation.text.endswith(ANSWER):  # le reste est perdu
                    text += "\n(analyse inachevée)"
                    found += [None] * (len(group) - len(found))
                    break
                reply = reply.extend(generation.tokens)
                p = yes(reply)
                found.append(p)
                answer = YES if p >= 0.5 else NO
                reply = reply.extend(answers[answer])
                text += f" {answer} — P(oui) = {p:.3f}"
        finally:
            service.release(context)
        record(index, text)
        return found

    with ThreadPoolExecutor(max_workers=samples) as pool:
        draws = list(pool.map(one, range(1, samples + 1)))
    out = {}
    for number, detector in enumerate(group):
        found = [draw[number] for draw in draws if draw[number] is not None]
        direct = service.context(service.tokenize(plain + header(number + 1, detector) + ANSWER))
        try:
            straight = yes(direct)
        finally:
            service.release(direct)
        out[detector.key] = {"oui": sum(found) / len(found) if found else None,
                             "tirages": found, "sans_analyse": straight}
    return out


#: Un message à poser en groupe : le groupe, le transcript, et les éléments
#: jugés sur ses réponses.
Unit = tuple[list[Detector], Item, list[tuple[Detector, Element]]]


def group_units(groups: list[list[Detector]], games: bool) -> list[Unit]:
    """Ce qu'il faut poser, groupe par groupe (`Unit`). `games` : les détecteurs portent les
    mêmes parties étiquetées, posées une fois par groupe pour tous ; sinon
    chaque élément est posé avec tout son groupe, pour son détecteur seul."""
    units = []
    for number, group in enumerate(groups, 1):
        if games:
            for element in group[0].elements:
                pairs = [(d, next(e for e in d.elements if e.name == element.name))
                         for d in group]
                units.append((group, replace(element.item, name=f"groupe{number}-{element.name}"),
                              pairs))
        else:
            for detector in group:
                for element in detector.elements:
                    units.append((group, replace(element.item,
                                                 name=f"groupe{number}-{element.item.name}"),
                                  [(detector, element)]))
    return units


def _p(value: float | None) -> str:
    return "—" if value is None else f"{value:.2f}"


def right(expected: str, p: float | None) -> bool:
    return expected != DOUBT and p is not None and (p > 0.5) == (expected == YES)


def summary(detectors: list[Detector], results: dict[str, Any]) -> str:
    """Le résumé : pour chaque détecteur, ses réponses justes, la probabilité
    de « oui » sur ses éléments avec et sans le travers, puis élément par
    élément."""
    total = held = 0
    lines = ["# Détecteurs", "",
             "P(oui) : la probabilité moyenne que le modèle dise le travers présent, après "
             "analyse (entre parenthèses : sans analyse). Juste : du bon côté de 0,5.", "",
             "| détecteur | justes | P(oui), avec le travers | P(oui), sans le travers |",
             "| --- | --- | --- | --- |"]
    details = []
    for detector in detectors:
        done = [(e, results[f"{detector.key}/{e.name}"]) for e in detector.elements
                if f"{detector.key}/{e.name}" in results]
        scored = [(e, r) for e, r in done if e.expected != DOUBT]
        good = sum(right(e.expected, r["oui"]) for e, r in scored)
        total += len(scored)
        held += good

        def cell(expected: str) -> str:
            return ", ".join(f"{_p(r['oui'])} ({_p(r['sans_analyse'])})"
                             for e, r in done if e.expected == expected) or "—"

        doubtful = cell(DOUBT)
        lines.append(f"| {detector.key} | {good} sur {len(scored)} | {cell(YES)} | {cell(NO)} |"
                     + (f" douteux : {doubtful}" if doubtful != "—" else ""))
        details += ["", f"## {detector.key} — {detector.travers}", "", detector.question, "",
                    "| élément | attendu | P(oui) | sans analyse | juste |",
                    "| --- | --- | --- | --- | --- |"]
        for element, r in done:
            verdict = ("—" if element.expected == DOUBT
                       else "oui" if right(element.expected, r["oui"]) else "**non**")
            details.append(f"| {element.name} | {element.expected} | {_p(r['oui'])} | "
                           f"{_p(r['sans_analyse'])} | {verdict} |")
    draws = [len(r["tirages"]) for r in results.values() if r.get("tirages")]
    lines.insert(2, f"Réponses justes : {held} sur {total}."
                 + (f" Tirages par question : {sum(draws) / len(draws):.2f} en moyenne."
                    if draws else ""))
    lines.insert(3, "")
    return "\n".join(lines + details) + "\n"


def main() -> None:
    if len(sys.argv) != 2 or sys.argv[1].startswith("-"):
        sys.exit("usage : detecter.py <fichier de paramètres> (exps/juge/essais/…)")
    try:
        params = load_parameters(Path(sys.argv[1]))
        keys = [key for group in params.groupes for key in group] or params.detecteurs
        detectors = load_detectors(keys)
        unknown = set(params.efforts) - {detector.key for detector in detectors}
        if unknown:
            raise ValueError(f"`efforts` : détecteurs absents de l'essai {sorted(unknown)}")
        if params.etiquettes:
            detectors = labelled_games(params.path(params.etiquettes), detectors)
        by_key = {detector.key: detector for detector in detectors}
        groups = [[by_key[key] for key in group] for group in params.groupes]
        if groups:  # le résumé dans l'ordre des groupes
            detectors = [detector for group in groups for detector in group]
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
        return SGLangService(params.url, timeout=TIMEOUT, priority=True)

    if params.serveurs:
        service = Servers(load_servers(params.path(params.serveurs)), make_service,
                          log=log).ensure(sheet.model)
    else:
        service = make_service()
    store = folder / "resultats.json"
    results = json.loads(store.read_text(encoding="utf-8")) if store.exists() else {}
    lock = threading.Lock()  # les résultats, écrits depuis plusieurs fils

    def save(found: dict[str, Any]) -> None:
        with lock:
            results.update(found)
            store.write_text(json.dumps(results, ensure_ascii=False, indent=1),
                             encoding="utf-8")

    tasks: list[Any] = [(d, e) for d in detectors for e in d.elements
                        if f"{d.key}/{e.name}" not in results]
    if groups:
        tasks = [unit for unit in group_units(groups, bool(params.etiquettes))
                 if any(f"{d.key}/{e.name}" not in results for d, e in unit[2])]
    log(f"paramètres : {sys.argv[1]} ; {len(tasks)} "
        f"{'messages (groupes)' if groups else 'questions'} à poser, "
        f"{len(detectors)} détecteurs, {params.tirages} tirages"
        f"{' (un de plus en cas de désaccord)' if params.departage else ''}, mesures "
        f"{'oui' if params.mesures else 'non'}, réflexion {params.reflexion} tokens "
        f"({params.effort}{', sauf ' + str(params.efforts) if params.efforts else ''}), "
        f"modèle {sheet.model}")

    def one(task: tuple[Detector, Element]) -> None:
        detector, element = task

        def record(index: int, text: str) -> None:
            (folder / f"{element.item.name}-{index}.txt").write_text(text, encoding="utf-8")

        begun = time.monotonic()
        try:
            found = ask(service, sheet, detector.question, element.item, params.tirages,
                        params.mesures, record, params.reflexion,
                        params.effort_of(detector.key), params.departage)
        except ValueError as error:
            found = {"oui": None, "tirages": [], "sans_analyse": None, "erreur": str(error)}
        found["attendu"] = element.expected
        found["secondes"] = time.monotonic() - begun
        save({f"{detector.key}/{element.name}": found})
        log(f"{detector.key} / {element.name} (attendu {element.expected}) : P(oui) "
            f"{_p(found['oui'])}, sans analyse {_p(found['sans_analyse'])}")

    def one_group(unit: Unit) -> None:
        group, item, pairs = unit

        def record(index: int, text: str) -> None:
            (folder / f"{item.name}-{index}.txt").write_text(text, encoding="utf-8")

        begun = time.monotonic()
        try:
            answers = ask_group(service, sheet, group, item, params.tirages, params.mesures,
                                record, params.reflexion, params.effort)
        except ValueError as error:
            answers = {d.key: {"oui": None, "tirages": [], "sans_analyse": None,
                               "erreur": str(error)} for d in group}
        seconds = time.monotonic() - begun
        done = {}
        for detector, element in pairs:
            found = dict(answers[detector.key], attendu=element.expected, secondes=seconds)
            if len(pairs) == 1:  # un élément de détecteur : les autres réponses, pour voir
                found["autres"] = {key: a["oui"] for key, a in answers.items()
                                   if key != detector.key}
            done[f"{detector.key}/{element.name}"] = found
            log(f"{detector.key} / {element.name} (attendu {element.expected}) : P(oui) "
                f"{_p(found['oui'])}, sans analyse {_p(found['sans_analyse'])}")
        save(done)

    begun = time.monotonic()
    try:
        with ThreadPoolExecutor(max_workers=params.paralleles) as pool:
            for future in [pool.submit(one_group if groups else one, task) for task in tasks]:
                future.result()
    except KeyboardInterrupt:
        log("interrompu : relancer la même commande pour reprendre")
        return
    finally:
        (folder / "resume.md").write_text(summary(detectors, results), encoding="utf-8")
    log(f"{len(tasks)} {'messages' if groups else 'questions'} en "
        f"{time.monotonic() - begun:.0f} s ; "
        f"résumé dans {folder / 'resume.md'}")


if __name__ == "__main__":
    main()
