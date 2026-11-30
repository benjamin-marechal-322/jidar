"""Calibre l'exposant de « couper la parole » sur des parties enregistrées :
pour chaque question <agir> où couper était possible, la probabilité brute
que le modèle donnait à couper (brute, telle que lue sur son numéro), selon
que le participant venait d'être coupé ou non ; puis, pour une série
d'exposants k, la fréquence de coupure qu'ils donneraient.

Usage : python exps/calibrage_coupures/coupures.py PARTIE.json.gz [...]
"""

import argparse
import re
import statistics
from collections import defaultdict
from pathlib import Path

from jidar import recording

#: Questions par seconde d'écoute : une par syllabe, une dizaine par seconde.
TICKS_PER_SECOND = 10
EXPONENTS = (1.0, 0.3, 0.1, 0.03, 0.01, 0.003, 0.001)

_SITUATION = re.compile(r"(?:à cet instant \(|Instant présent : )([^\n]*?)\)? ?(?::|\.)?\n")


def prompts(entries):
    """Les textes des prompts d'une série, reconstitués depuis leurs
    différences (conception 8.3)."""
    text = ""
    for entry in entries:
        prompt = entry["prompt"]
        if "text" in prompt:
            text = prompt["text"]
        else:
            start, end, middle = prompt["diff"]
            text = text[:start] + middle + text[len(text) - end:]
        yield text


def situation(text: str) -> str:
    """L'état présent dit dans la question <agir> (la dernière du prompt)."""
    found = _SITUATION.findall(text[-600:])
    return found[-1].lower() if found else ""


def classify(state: str) -> str | None:
    if "te couper la parole" in state:
        return "vient d'être coupé"
    if "vient de commencer à parler" in state:
        return "l'autre commence"
    if "en train de parler" in state:
        return "l'autre parle"
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("parties", nargs="+")
    args = parser.parse_args()
    raw: dict[str, list[float]] = defaultdict(list)
    taken: dict[str, int] = defaultdict(int)
    for path in args.parties:
        data = recording.read(path)
        for pid, outputs in data["llm"].items():
            decisions = outputs["decision"]
            for entry, text in zip(decisions, prompts(decisions)):
                if "parole" not in entry["options"]:
                    continue
                kind = classify(situation(text))
                if kind is None:
                    continue
                p = entry["expected"][entry["options"].index("parole")]
                raw[kind].append(p)
                taken[kind] += entry["options"][entry["action"]] == "parole"
        print(f"lu : {Path(path).parent.parent.name}/{Path(path).name}")
    for kind, values in raw.items():
        values.sort()
        quantiles = [values[int(q * (len(values) - 1))] for q in (0.5, 0.9, 0.99)]
        print(f"\n{kind} : {len(values)} questions, coupures tirées {taken[kind]}")
        print("  p brute : moyenne {:.4f}, médiane {:.2g}, 90 % {:.2g}, 99 % {:.2g}".format(
            statistics.mean(values), *quantiles))
        for k in EXPONENTS:
            per_tick = statistics.mean(1 - (1 - p) ** k for p in values)
            seconds = 1 / (per_tick * TICKS_PER_SECOND) if per_tick else float("inf")
            print(f"  k = {k:<6} : {per_tick:.4f} par question, une coupure toutes les "
                  f"{seconds:.1f} s d'écoute en moyenne")


if __name__ == "__main__":
    main()
