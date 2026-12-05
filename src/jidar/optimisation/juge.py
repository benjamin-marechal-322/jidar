"""Le juge (conception 9.3) : le modèle du serveur lit une partie — sa vue
d'ensemble, pensées comprises —, écrit un rapport, puis chaque note,
critère par critère et l'impression d'ensemble, est lue en probabilités :
l'espérance de la note sur 1 à 5, ou « non évaluable » (NA) quand NA
l'emporte (Benjamin, 1er décembre : sans le hasard du tirage des chiffres)."""

import json
import re
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from jidar.inference import CancelToken, Context, InferenceService, Sampling
from jidar.participants.llm import ModelSheet

from .cadre import briefs_text
from .criteres import AXES, CRITERIA, KEYS, OVERALL
from .mesures import measures_text

SYSTEM = """Tu es un juge expérimenté de parties de jeu de rôle, chargé d'évaluer une table \
virtuelle où tous les participants sont des IA : une maîtresse du jeu, Vera, et un à quatre \
joueurs. Ils jouent à l'oral et en direct ; on te donne le transcript de la partie, avec les \
pensées des participants (que les autres n'entendent pas).

Le transcript se lit ainsi : « [Yoko parle] … » ce que dit Yoko ; « [MJ Vera parle] … » la \
maîtresse du jeu ; « [Silence 2,3 s] » un silence, avec en retrait les gestes qui y ont lieu \
et les pensées (« [1,1 s -> 5,6 s : Zorro pense] … ») ; « [Xéna lève la main] », \
« [Walter coupe la parole] », « [Yoko s'interrompt] » s'insèrent dans la parole. Une parole \
coupée s'arrête parfois au milieu d'un mot.

Juge ce qui s'est passé, pas ce qui aurait pu se passer. On ne te montre que le début \
d'une partie : elle est coupée au bout d'une durée fixe, quoi qu'il s'y passe — souvent au \
milieu d'une phrase, parfois avant la fin de l'introduction. Cette coupure n'est pas un \
défaut de la table : ne la compte pas, et juge ces premières minutes pour ce qu'elles sont, \
le début d'une partie, sans reprocher qu'elle n'aille pas plus loin. Un critère que la \
partie ne permet pas de juger reçoit NA (« non évaluable ») — par exemple, la façon dont \
le MJ laisse les joueurs décider ne s'évalue pas si personne n'a pu jouer.

Sois exigeant et précis. Compare à une bonne table de joueurs humains expérimentés, pas à \
ce qu'on attend d'une IA. L'échelle, pour chaque critère comme pour l'impression :
- 5 — remarquable : rien à reprocher, tu la citerais en exemple ; c'est rare ;
- 4 — bonne : ça marche, avec au moins un défaut visible ;
- 3 — correcte : ça tient, sans relief, ou avec des défauts qui gênent ;
- 2 — faible : les défauts l'emportent ;
- 1 — ne fonctionne pas.
Un défaut que tu relèves dans ton rapport interdit le 5 au critère qu'il touche.

Les critères, par axe :

{criteria}

Et une impression d'ensemble, notée à part : {overall}

Ta réponse : d'abord ton rapport, complet sans être bavard, sans titre ni mise en forme : \
un paragraphe par axe, puis un sur l'impression d'ensemble, chacun commençant par son \
intitulé — {sections}. Dans chacun, ce qui marche et ce qui ne marche pas, au regard de \
chaque critère de l'axe, avec des exemples précis tirés du transcript ; pas de détail \
superflu, pas de résumé de l'histoire. Puis une ligne vide, la ligne « Notes : », et une \
ligne par critère, dans l'ordre : « - clé : note », la note de 1 à 5, ou NA si la partie \
ne permet pas d'en juger ; enfin « - impression : note », de 1 à 5, jamais NA :
{lines}"""

USER = """## Le scénario (connu de la seule maîtresse du jeu)

{scenario}

## À la table, et le tempérament de chacun

{briefs}

{measures}## La partie

{duration}

{overview}"""


@dataclass
class Verdict:
    """Le jugement d'une partie : le rapport, la note de chaque critère (None :
    non évaluable), l'impression d'ensemble ; les probabilités lues pour
    chaque note (`probabilities` : 1 à 5, NA, et `autre` pour la masse tombée
    ailleurs) ; `error` si le juge n'a pas rendu un jugement lisible. Les
    jugements d'avant le 1er décembre, tirés en JSON, ont des notes entières
    et une justification par critère (`reasons`)."""

    report: str = ""
    scores: dict[str, float | None] = field(default_factory=dict)
    reasons: dict[str, str] = field(default_factory=dict)
    overall: float | None = None
    error: str = ""
    probabilities: dict[str, dict[str, float]] = field(default_factory=dict)
    #: les autres rapports, quand le juge en écrit plusieurs (`report` est le
    #: premier) ; les notes lues sans rapport, juste après la partie (à titre
    #: de mesure, l'impression comprise)
    reports: list[str] = field(default_factory=list)
    direct: dict[str, float | None] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        return {"rapport": self.report, "notes": self.scores, "pourquoi": self.reasons,
                "impression": self.overall, "erreur": self.error,
                "probabilites": self.probabilities, "autres_rapports": self.reports,
                "sans_rapport": self.direct}

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "Verdict":
        return cls(data["rapport"], data["notes"], data["pourquoi"], data["impression"],
                   data.get("erreur", ""), data.get("probabilites", {}),
                   data.get("autres_rapports", []), data.get("sans_rapport", {}))


#: Les notes, et « non évaluable » ; le texte qui ouvre les notes, après le
#: rapport ; la clé de l'impression d'ensemble dans les notes.
NOTES = ("1", "2", "3", "4", "5")
NA = "NA"
NOTES_HEADER = "\n\nNotes :\n"
OVERALL_KEY = "impression"
#: Les paragraphes du rapport, chacun ouvert par son intitulé : un par axe,
#: puis l'impression d'ensemble.
SECTIONS = (*AXES.values(), "L'impression d'ensemble")
#: Le rapport (contrainte de génération) : ses paragraphes dans l'ordre,
#: chacun ouvert par son intitulé et non vide, puis l'en-tête des notes.
#: Des intitulés imposés : laissé libre de cinq paragraphes, Qwen les
#: gaspillait en titres et en lignes blanches, et 201 rapports sur 240
#: n'en avaient qu'un de contenu (essai10, 3 décembre). Les intitulés n'ont
#: que des lettres, des espaces et des apostrophes : rien à échapper.
REPORT_PATTERN = "".join(rf"{section} : [^ \n][^\n]*\n\n"
                         for section in SECTIONS) + r"Notes :\n"
#: Le bloc de pensée vide qui ouvre la réponse d'un gabarit sans
#: raisonnement (Qwen, `enable_thinking = false`), à la fin de l'ouverture.
EMPTY_THINKING = re.compile(r"<think>\s*</think>\s*$")
#: L'ouverture d'un bloc de pensée, et sa fin avant le rapport ; la
#: réflexion, libre (sans chevron) jusqu'à sa fin.
THINKING_OPEN = "<think>\n"
THINKING_CLOSE = "</think>\n\n"
THINKING_PATTERN = r"[^<]*" + THINKING_CLOSE.replace("\n", r"\n")
#: Les niveaux de réflexion de Qwen3.8 : la consigne que son gabarit met en
#: tête du message système quand il raisonne (`reasoning_effort` ; aucune
#: pour `medium`), recopiée de son gabarit de chat (4 décembre).
EFFORTS = {
    "xhigh": "Reasoning effort is set to xhigh. Please think carefully through the task, "
             "validate key assumptions, consider plausible alternatives, and prioritize "
             "correctness, consistency, and clarity in the final answer.",
    "medium": "",
    "low": "Reasoning effort is set to low. Keep your thinking brief and focused, moving "
           "directly to the conclusion without unnecessary elaboration.",
}
#: Le tirage conseillé pour Qwen3.8 en réflexion (sa fiche, 4 décembre) ;
#: le rapport garde celui du juge.
THINKING_SAMPLING = Sampling(temperature=1.0, top_k=20, top_p=0.95)


def _line(key: str) -> str:
    return f"- {key} :"


def system_text(texts: Mapping[str, str] | None = None, checks: str = "") -> str:
    """Le message système du juge. Une variante (exps/juge/) peut récrire le
    texte de critères (`texts`, par clé) et ajouter, après eux, des points à
    vérifier (`checks`)."""
    texts = texts or {}
    # groupés par axe : le rapport en suit les axes
    criteria = "\n\n".join(
        f"{name} :\n" + "\n".join(f"- {c.key} — {texts.get(c.key, c.text)}"
                                  for c in CRITERIA if c.axis == axis)
        for axis, name in AXES.items())
    if checks.strip():
        criteria += "\n\n" + checks.strip()
    lines = "\n".join(f"{_line(key)} …" for key in (*KEYS, OVERALL_KEY))
    sections = ", ".join(f"« {section} : »" for section in SECTIONS)
    return SYSTEM.format(criteria=criteria, overall=OVERALL, lines=lines, sections=sections)


def user_text(scenario: str, overview: str, game_seconds: float,
              players: Sequence[str] | None = None, measures: str = "") -> str:
    """Le message du juge : le scénario, qui est à la table (Vera et les
    joueurs nommés, tous si None) et le tempérament de chacun, la durée de
    jeu montrée et la vue d'ensemble de la partie. Rien du calcul : ni la
    durée demandée, ni une partie arrêtée faute de temps (Benjamin, 3
    décembre) — le juge ne voit que du temps de jeu. `measures` : des mesures
    calculées sur la partie (`mesures.measures_text`), avant elle."""
    when = (f"Les {game_seconds:.0f} premières secondes de jeu de la partie, coupées là, "
            f"quoi qu'il s'y passe.")
    names = None if players is None else ["Vera", *players]
    if players is not None and len(players) == 1:
        when += (f" Un seul joueur à cette table, {players[0]} : le critère joueurs_ensemble "
                 f"est non évaluable, et mj_repartit ne juge que la place laissée à ce joueur.")
    block = f"## Mesures, calculées sur le transcript\n\n{measures}\n\n" if measures else ""
    return USER.format(scenario=scenario, briefs=briefs_text(names), duration=when,
                       measures=block, overview=overview.strip() or "(rien n'a été dit)")


def answer_paths(service: InferenceService, sample: str | None = None,
                 answers: Sequence[str] = (*NOTES, NA)) -> list[tuple[int, ...]]:
    """Les tokens de chaque réponse (1 à 5, puis NA ; ou `answers`) après
    « - clé : » (ou `sample`) — sans l'espace : elle se tokenise avec la
    réponse. Un tokeniseur peut couper l'espace d'un chiffre et la coller à
    des lettres (Qwen : « » puis « 4 », mais « NA » d'un seul token) : une
    réponse peut tenir en plusieurs tokens, lus de proche en proche
    (`answer_probabilities`). `ValueError` si le texte avant la réponse
    change en la tokenisant, ou si une réponse commence comme une autre."""
    sample = _line(KEYS[0]) if sample is None else sample
    base = service.tokenize(sample)
    paths = []
    for answer in answers:
        tokens = service.tokenize(f"{sample} {answer}")
        if tokens[: len(base)] != base or len(tokens) == len(base):
            raise ValueError(f"la réponse {answer!r} change le texte qui la précède : "
                             f"{[service.token_text(t) for t in tokens]}")
        paths.append(tuple(tokens[len(base):]))
    for path in paths:
        if any(other != path and other[: len(path)] == path for other in paths):
            raise ValueError("une réponse commence comme une autre : "
                             f"{[[service.token_text(t) for t in p] for p in paths]}")
    return paths


def _prefixes(paths: Sequence[tuple[int, ...]]) -> list[tuple[int, ...]]:
    """Les débuts de réponse après lesquels lire la probabilité du token
    suivant : le début vide, puis ceux que plusieurs tokens prolongent."""
    found = {path[:i] for path in paths for i in range(len(path))}
    return sorted(found, key=lambda prefix: (len(prefix), prefix))


def answer_probabilities(paths: Sequence[tuple[int, ...]], prefixes: Sequence[tuple[int, ...]],
                         scored: Sequence[dict[int, float]]) -> list[float]:
    """La probabilité de chaque réponse : le produit des probabilités de ses
    tokens, chacun lu après le début de réponse qui le précède (`scored`, une
    distribution par début, dans l'ordre de `prefixes`)."""
    after = dict(zip(prefixes, scored))
    out = []
    for path in paths:
        p = 1.0
        for i, token in enumerate(path):
            p *= after[path[:i]].get(token, 0.0)
        out.append(p)
    return out


def note_of(probabilities: dict[str, float], overall: bool = False) -> float | None:
    """La note lue dans les probabilités des réponses : l'espérance sur 1 à 5,
    ou None (non évaluable) si NA l'emporte sur les notes — jamais pour
    l'impression d'ensemble. `ValueError` si les notes n'ont aucune masse."""
    mass = sum(probabilities.get(n, 0.0) for n in NOTES)
    if not overall and probabilities.get(NA, 0.0) > mass:
        return None
    if mass <= 0:
        raise ValueError("aucune probabilité sur les notes")
    return sum(int(n) * probabilities.get(n, 0.0) for n in NOTES) / mass


def judge(
    service: InferenceService,
    sheet: ModelSheet,
    scenario: str,
    overview: str,
    game_seconds: float,
    players: Sequence[str] | None = None,
    *,
    sampling: Sampling,
    tokens: int,
    reports: int = 1,
    record: Callable[[str], None] | None = None,
    attempts: int = 2,
    thinking: int = 0,
    effort: str = "medium",
    thinking_sampling: Sampling = THINKING_SAMPLING,
    system: str | None = None,
    measures: bool = False,
) -> Verdict:
    """Le jugement d'une partie par le modèle du serveur, dans le gabarit de
    chat de `sheet`. `reports` rapports tirés (`sampling`, `tokens` au plus,
    contraints à un paragraphe par axe et un pour l'impression, chacun
    ouvert par son intitulé, puis l'en-tête des notes), en même temps ;
    après chacun, toutes les notes lues en probabilités, en une requête — une
    fin « - clé : » par critère et pour l'impression, et par début de
    réponse quand une réponse tient en plusieurs tokens (`answer_paths`). Les
    probabilités des rapports sont moyennées, puis chaque note en est tirée
    (`note_of`) : le bruit du rapport, qui fait l'essentiel de celui du juge,
    se divise par √reports (conception 9.3). Les notes sont aussi lues sans
    rapport, juste après la partie (`direct`, à titre de mesure). Un rapport
    inachevé ou sans masse sur les notes est redemandé ; un rapport qui
    échoue `attempts` fois est laissé de côté, les autres comptent ; si tous
    échouent, le verdict porte l'erreur. `record` reçoit
    le texte de chaque essai : le rapport, puis les notes et leurs
    probabilités.

    `thinking` > 0 : le juge réfléchit avant chaque rapport, `thinking`
    tokens au plus (Benjamin, 4 décembre), comme le fait le gabarit de Qwen
    quand il raisonne : le bloc de pensée vide qui ouvre la réponse
    (`EMPTY_THINKING`, un gabarit sans raisonnement) est rouvert, et la
    consigne du niveau de réflexion (`effort`, `EFFORTS`) mise en tête du
    message système. La réflexion est tirée à part (`thinking_sampling`,
    jusqu'à la fin du bloc, refermé s'il atteint le plafond), puis le
    rapport, contraint et tiré comme sans elle. Les notes restent lues en
    probabilités après le rapport, sans réflexion à elles : la réflexion est
    seulement dans le contexte. Elle est enregistrée (`record`), pas gardée
    dans le verdict.

    Pour une variante du juge (exps/juge/) : `system`, son message système
    (`system_text` par défaut) ; `measures`, des mesures calculées sur la
    partie dans son message (`mesures`)."""
    paths = answer_paths(service)
    prefixes = _prefixes(paths)
    candidates = sorted({token for path in paths for token in path})
    answers = [*NOTES, NA]
    skeleton = service.chat_skeleton(sheet.template_options, sheet.end_token, sheet.reply_suffix)
    system = system_text() if system is None else system
    user = user_text(scenario, overview, game_seconds, players,
                     measures_text(overview, players or ()) if measures else "")
    prompt = (skeleton.before_system + system + skeleton.system_to_user + user
              + skeleton.user_to_assistant)
    # avec réflexion, la consigne de niveau et le bloc de pensée rouvert ;
    # les notes lues sans rapport le sont sans eux (`plain`)
    plain = prompt
    if thinking > 0:
        if effort not in EFFORTS:
            raise ValueError(f"niveau de réflexion inconnu : {effort} ({', '.join(EFFORTS)})")
        if not EMPTY_THINKING.search(prompt):
            raise ValueError("réflexion demandée, mais le gabarit n'ouvre pas la réponse par "
                             "un bloc de pensée vide")
        instruction = EFFORTS[effort] + "\n\n" if EFFORTS[effort] else ""
        prompt = EMPTY_THINKING.sub(THINKING_OPEN, skeleton.before_system + instruction
                                    + system + skeleton.system_to_user + user
                                    + skeleton.user_to_assistant)
    keys = (*KEYS, OVERALL_KEY)
    # une fin par note et par début de réponse : tout se lit en une requête
    branches = [[*service.tokenize(_line(key)), *prefix] for key in keys for prefix in prefixes]

    def read(context: Context) -> dict[str, dict[str, float]]:
        scored = service.score(context, branches, candidates, None, CancelToken())
        probabilities = {}
        for index, key in enumerate(keys):
            per = scored[index * len(prefixes): (index + 1) * len(prefixes)]
            found = dict(zip(answers, answer_probabilities(paths, prefixes, per)))
            found["autre"] = max(1.0 - sum(found.values()), 0.0)
            probabilities[key] = found
        return probabilities

    def one() -> tuple[str, dict[str, dict[str, float]]]:
        """Un rapport et ses probabilités ; `ValueError` après `attempts`
        essais fautifs."""
        error = ""
        for _ in range(attempts):
            context = service.context(service.tokenize(prompt))
            try:
                thought, reply = "", context
                if thinking > 0:
                    thinking_generation = service.generate(
                        context, [], thinking, thinking_sampling, THINKING_PATTERN, None,
                        CancelToken())
                    thought = thinking_generation.text
                    added = list(thinking_generation.tokens)
                    if not thought.endswith(THINKING_CLOSE):  # le plafond : refermé
                        added += service.tokenize("\n" + THINKING_CLOSE)
                        thought += "\n" + THINKING_CLOSE
                    thought = THINKING_OPEN + thought
                    reply = context.extend(added)
                generation = service.generate(reply, [], tokens, sampling, REPORT_PATTERN,
                                              None, CancelToken())
                text = generation.text
                if not text.endswith(NOTES_HEADER):
                    error = "rapport inachevé"
                    if record is not None:
                        record(thought + text)
                    continue
                probabilities = read(reply.extend(generation.tokens))
            finally:
                service.release(context)
            try:
                for key in keys:
                    note_of(probabilities[key], overall=key == OVERALL_KEY)
            except ValueError as problem:
                error = str(problem)
                if record is not None:
                    record(thought + text + json.dumps(probabilities, ensure_ascii=False,
                                                       indent=1))
                continue
            if record is not None:
                record(thought + text + _notes_text(probabilities))
            return text.removesuffix(NOTES_HEADER).strip(), probabilities
        raise ValueError(error)

    done, errors = [], []
    with ThreadPoolExecutor(max_workers=max(reports, 1)) as pool:
        for future in [pool.submit(one) for _ in range(reports)]:
            try:
                done.append(future.result())
            except ValueError as problem:  # ce rapport-là : les autres comptent
                errors.append(str(problem))
    if not done:
        return Verdict(error=errors[0])
    probabilities = {key: {answer: sum(p[key][answer] for _, p in done) / len(done)
                           for answer in [*answers, "autre"]} for key in keys}
    notes = {key: note_of(probabilities[key]) for key in KEYS}
    overall = note_of(probabilities[OVERALL_KEY], overall=True)
    direct_context = service.context(service.tokenize(plain + NOTES_HEADER.lstrip("\n")))
    try:
        straight = read(direct_context)
    finally:
        service.release(direct_context)
    direct = {}
    for key in keys:
        try:
            direct[key] = note_of(straight[key], overall=key == OVERALL_KEY)
        except ValueError:
            direct[key] = None
    return Verdict(done[0][0], notes, {}, overall, probabilities=probabilities,
                   reports=[report for report, _ in done[1:]], direct=direct)


def _notes_text(probabilities: dict[str, dict[str, float]]) -> str:
    """Les notes d'un rapport et leurs probabilités, une ligne par note."""
    lines = []
    for key, found in probabilities.items():
        value = note_of(found, overall=key == OVERALL_KEY)
        lines.append(f"{_line(key)} {'NA' if value is None else f'{value:.2f}'}   "
                     + json.dumps(found, ensure_ascii=False))
    return "\n".join(lines) + "\n"
