"""Le juge (conception 9) : le modèle du serveur lit une partie — sa vue
d'ensemble, pensées comprises — et la juge critère par critère, de 1 à 5 ou
« non évaluable », avec un court rapport et une impression d'ensemble."""

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from .cadre import briefs_text
from .criteres import CRITERIA, KEYS, OVERALL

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
partie ne permet pas de juger reçoit la note null (« non évaluable ») — par exemple, la \
façon dont le MJ laisse les joueurs décider ne s'évalue pas si personne n'a pu jouer.

Sois exigeant et précis. Compare à une bonne table de joueurs humains expérimentés, pas à \
ce qu'on attend d'une IA. L'échelle, pour chaque critère comme pour l'impression :
- 5 — remarquable : rien à reprocher, tu la citerais en exemple ; c'est rare ;
- 4 — bonne : ça marche, avec au moins un défaut visible ;
- 3 — correcte : ça tient, sans relief, ou avec des défauts qui gênent ;
- 2 — faible : les défauts l'emportent ;
- 1 — ne fonctionne pas.
Un défaut que tu relèves, dans ton rapport ou dans un « pourquoi », interdit le 5 au \
critère qu'il touche ; un 5 dit dans son « pourquoi » ce qui le rend remarquable.

Les critères :
{criteria}

Et une impression d'ensemble, notée à part : {overall}

Réponds uniquement par un objet JSON, sans rien autour :
{{"rapport": "quatre à huit phrases : ce qui marche, ce qui ne marche pas, avec des exemples \
précis tirés du transcript",
 "criteres": {{{schema}}},
 "impression": 3}}
où chaque critère est {{"note": 1 à 5 ou null, "pourquoi": "une phrase"}}, et l'impression \
d'ensemble un entier de 1 à 5, jamais null."""

USER = """## Le scénario (connu de la seule maîtresse du jeu)

{scenario}

## À la table, et le tempérament de chacun

{briefs}

## La partie

{duration}

{overview}"""


@dataclass
class Verdict:
    """Le jugement d'une partie : le rapport, la note de chaque critère (None :
    non évaluable) et sa justification, l'impression d'ensemble ; `error`
    si le juge n'a pas rendu un jugement lisible."""

    report: str = ""
    scores: dict[str, int | None] = field(default_factory=dict)
    reasons: dict[str, str] = field(default_factory=dict)
    overall: int | None = None
    error: str = ""

    def to_json(self) -> dict[str, Any]:
        return {"rapport": self.report, "notes": self.scores, "pourquoi": self.reasons,
                "impression": self.overall, "erreur": self.error}

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "Verdict":
        return cls(data["rapport"], data["notes"], data["pourquoi"], data["impression"],
                   data.get("erreur", ""))


def system_text() -> str:
    criteria = "\n".join(f"- {c.key} — {c.text}" for c in CRITERIA)
    schema = ", ".join(f'"{key}": {{...}}' for key in KEYS)
    return SYSTEM.format(criteria=criteria, overall=OVERALL, schema=schema)


def user_text(scenario: str, overview: str, game_seconds: float, duration: float,
              stopped: bool, players: Sequence[str] | None = None) -> str:
    """Le message du juge : le scénario, qui est à la table (Vera et les
    joueurs nommés, tous si None) et le tempérament de chacun, la durée et la
    vue d'ensemble de la partie."""
    if stopped:
        when = (f"La partie devait être montrée sur {duration:.0f} s de jeu ; trop lente à "
                f"calculer, elle a été arrêtée à {game_seconds:.0f} s.")
    else:
        when = (f"Les {game_seconds:.0f} premières secondes de jeu de la partie, coupées là, "
                f"quoi qu'il s'y passe.")
    names = None if players is None else ["Vera", *players]
    if players is not None and len(players) == 1:
        when += (f" Un seul joueur à cette table, {players[0]} : le critère joueurs_ensemble "
                 f"est non évaluable, et mj_repartit ne juge que la place laissée à ce joueur.")
    return USER.format(scenario=scenario, briefs=briefs_text(names), duration=when,
                       overview=overview.strip() or "(rien n'a été dit)")


def _score(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float) or value != int(value) \
            or not 1 <= value <= 5:
        raise ValueError(f"note hors de 1 à 5 : {value!r}")
    return int(value)


def parse(answer: str) -> Verdict:
    """Le jugement écrit par le modèle : l'objet JSON de sa réponse ;
    `ValueError` s'il est absent, mal formé ou incomplet. Deux écarts de
    Gemma sont admis (essai6 de l'optimisation) : l'impression d'ensemble
    rangée parmi les critères, et l'accolade des critères oubliée à la fin."""
    found = re.search(r"\{.*\}", answer, re.S)
    if not found:
        raise ValueError("pas d'objet JSON dans la réponse")
    try:
        data = json.loads(found.group())
    except json.JSONDecodeError as error:
        try:
            data = json.loads(found.group() + "}")
        except json.JSONDecodeError:
            raise ValueError(f"JSON mal formé : {error}") from None
    if not isinstance(data, dict) or not isinstance(data.get("criteres"), dict):
        raise ValueError("objet sans « criteres »")
    criteria = data["criteres"]
    missing = [key for key in KEYS if key not in criteria]
    if missing:
        raise ValueError(f"critères absents : {missing}")
    scores, reasons = {}, {}
    for key in KEYS:
        item = criteria[key]
        if not isinstance(item, dict) or "note" not in item:
            raise ValueError(f"critère {key} sans note")
        scores[key] = _score(item["note"])
        reasons[key] = str(item.get("pourquoi", ""))
    overall = _score(data.get("impression", criteria.get("impression")))
    if overall is None:
        raise ValueError("impression d'ensemble absente")
    return Verdict(str(data.get("rapport", "")), scores, reasons, overall)


def judge(ask: Callable[[str, str], str], scenario: str, overview: str, game_seconds: float,
          duration: float, stopped: bool, players: Sequence[str] | None = None,
          attempts: int = 2) -> Verdict:
    """Le jugement d'une partie ; `ask(système, utilisateur)` interroge le
    modèle. Une réponse illisible est redemandée, l'erreur en tête ; après
    `attempts` essais, le verdict porte l'erreur."""
    system = system_text()
    user = user_text(scenario, overview, game_seconds, duration, stopped, players)
    error = ""
    for _ in range(attempts):
        prompt = user if not error else (
            f"{user}\n\n(Ta réponse précédente était illisible : {error}. Réponds uniquement "
            f"par l'objet JSON demandé.)")
        try:
            return parse(ask(system, prompt))
        except ValueError as problem:
            error = str(problem)
    return Verdict(error=error)
