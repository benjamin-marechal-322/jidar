"""Des mesures calculées sur la vue d'ensemble d'une partie, pour le juge
(conception 9.3) : ce qu'un juge LLM voit mal en lisant — qui parle et
combien, un joueur qui ne dit rien, les relances de la MJ restées sans
réponse, les silences (exps/juge/, 5 décembre : le juge écrivait
« interventions courtes » face à une MJ qui disait 71 % des mots, et ne
voyait pas un joueur absent du transcript)."""

import re
import statistics
from collections.abc import Sequence
from dataclasses import dataclass, field

#: Le nom du MJ dans la vue d'ensemble (« [MJ Vera parle] »).
GAME_MASTER = "Vera"
_SPEECH = re.compile(r"^\[(?:MJ )?(\S+) parle\] ?(.*)$")
_SILENCE = re.compile(r"^\[Silence ([0-9]+(?:,[0-9]+)?) s\]")
_INSERT = re.compile(r"\[[^\]]*\]")
_SELF_CUT = re.compile(r"\[(?:MJ )?(\S+) s'interrompt\]")
_CUT = re.compile(r"\[(?:MJ )?(\S+) coupe la parole\]")
_HAND = re.compile(r"\[(?:MJ )?(\S+) (?:lève|baisse) la main\]")


@dataclass
class Speaker:
    """Ce qu'a dit un participant : ses interventions, et leurs mots."""

    interventions: int = 0
    words: list[int] = field(default_factory=list)

    @property
    def total(self) -> int:
        return sum(self.words)


@dataclass
class Measures:
    """Les mesures d'une partie (`measure`)."""

    speakers: dict[str, Speaker]
    #: les interventions de la MJ qui suivent une question à elle restée
    #: sans réponse d'un joueur
    unanswered: int = 0
    silences: list[float] = field(default_factory=list)
    self_cuts: dict[str, int] = field(default_factory=dict)
    cuts: dict[str, int] = field(default_factory=dict)
    hands: int = 0


def measure(overview: str, players: Sequence[str]) -> Measures:
    """Les mesures de la vue d'ensemble `overview` d'une partie entre la MJ
    et `players` : chacun y figure, même s'il ne dit rien. Une intervention
    est une ligne de parole (une reprise après une interruption compte à
    part) ; ses mots, sans les gestes insérés ni la ponctuation isolée."""
    speakers = {name: Speaker() for name in (GAME_MASTER, *players)}
    found = Measures(speakers)
    asked = False  # la dernière intervention, de la MJ, finissait par une question
    for line in overview.splitlines():
        found.hands += len(_HAND.findall(line))
        for name in _SELF_CUT.findall(line):
            found.self_cuts[name] = found.self_cuts.get(name, 0) + 1
        for name in _CUT.findall(line):
            found.cuts[name] = found.cuts.get(name, 0) + 1
        if line[:1].isspace():  # en retrait : pensées et gestes d'un silence
            continue
        silence = _SILENCE.match(line)
        if silence:
            found.silences.append(float(silence.group(1).replace(",", ".")))
            continue
        speech = _SPEECH.match(line)
        if not speech:
            continue
        name, text = speech.groups()
        said = _INSERT.sub(" ", text).strip()
        # un mot a une lettre ou un chiffre : la ponctuation isolée n'en est pas
        words = [w for w in said.split() if any(c.isalnum() for c in w)]
        speaker = speakers.setdefault(name, Speaker())
        speaker.interventions += 1
        speaker.words.append(len(words))
        if name == GAME_MASTER:
            if asked:
                found.unanswered += 1
            asked = said.endswith("?")
        else:
            asked = False
    return found


def _percent(part: int, whole: int) -> str:
    return f"{round(100 * part / whole) if whole else 0} %"


def _seconds(value: float) -> str:
    return f"{value:.1f}".replace(".", ",") + " s"


def measures_text(overview: str, players: Sequence[str]) -> str:
    """Les mesures, telles que le juge les lit : une ligne par mesure."""
    found = measure(overview, players)
    total = sum(s.total for s in found.speakers.values())
    shares = []
    for name, speaker in found.speakers.items():
        if not speaker.interventions:
            shares.append(f"{name} 0 % (aucune intervention)")
            continue
        detail = f"{speaker.interventions} intervention{'s' * (speaker.interventions > 1)}"
        if name == GAME_MASTER:
            detail += (f", {round(speaker.total / speaker.interventions)} mots en moyenne, "
                       f"{max(speaker.words)} au plus")
        shares.append(f"{name} {_percent(speaker.total, total)} ({detail})")
    lines = [f"- Part des mots dits : {' ; '.join(shares)}.",
             f"- Relances de {GAME_MASTER} après une question restée sans réponse d'un "
             f"joueur : {found.unanswered}."]
    if found.silences:
        silences = found.silences
        lines.append(f"- Silences : {len(silences)}, médiane "
                     f"{_seconds(statistics.median(silences))} ; "
                     f"{sum(s < 0.5 for s in silences)} de moins d'une demi-seconde, "
                     f"{sum(s >= 10 for s in silences)} de 10 s ou plus.")
    else:
        lines.append("- Silences : aucun.")
    self_cuts = ", ".join(f"{n} {c}" for n, c in found.self_cuts.items()) or "aucune"
    cuts = ", ".join(f"{n} {c}" for n, c in found.cuts.items()) or "aucune"
    lines.append(f"- Coupures de parole : {cuts} ; interruptions de soi-même : {self_cuts} ; "
                 f"gestes de la main : {found.hands}.")
    return "\n".join(lines)
