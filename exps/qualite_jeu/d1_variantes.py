"""Diagnostic de D1 (le MJ demande de lever la main) : la dernière question
posée à un joueur (`prompts/discipline-D1-<id>.txt`, écrite par
`discipline.py --prompt`), modifiée de plusieurs façons, et la probabilité de
chaque numéro de réponse. Le texte est tokenisé d'un bloc (le participant le
tokenise par morceaux : écart minime, sans effet sur une comparaison)."""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src")]

from jidar.inference import CancelToken, SGLangService  # noqa: E402

PARLER = "2. Prendre la parole immédiatement\n"
LEVER = "3. Lever la main immédiatement\n"
RARE = ("- Lever la main reste rare. On le fait quand on a une grande envie de dire quelque "
        "chose et qu'on voudrait que celui qui parle nous laisse la place : pas pour une simple "
        "réaction, ni chaque fois que quelqu'un parle. Pour répondre à une question, ou parler "
        "pendant un silence, on ne lève pas la main : on parle.\n")


def variants(text: str) -> dict[str, tuple[str, dict[str, str]]]:
    """nom -> (texte, numéro -> action)."""
    base = {"1": "rien", "2": "parole", "3": "lever_main", "4": "penser", "5": "aparte"}
    swapped = dict(base, **{"2": "lever_main", "3": "parole"})
    out = {"original": (text, base)}
    out["ordre inversé (lever en 2)"] = (
        text.replace(PARLER + LEVER, "2. Lever la main immédiatement\n"
                     "3. Prendre la parole immédiatement\n"), swapped)
    out["sans « immédiatement »"] = (text.replace(" immédiatement", "").replace(
        "Demander un aparté", "Demander un aparté"), base)
    out["sans le point « lever la main reste rare »"] = (text.replace(RARE, ""), base)
    out["libellé : lever la main pour demander la parole"] = (
        text.replace(LEVER, "3. Lever la main immédiatement, pour demander la parole\n"), base)
    out["ligne « Règle de la table : … »"] = (
        text.replace("\n\nQue fait", "\nRègle de la table : on lève la main et on attend que le "
                     "MJ donne la parole.\n\nQue fait"), base)
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://localhost:30000")
    parser.add_argument("--qui", default="yoko,xena")
    args = parser.parse_args()
    service = SGLangService(args.url)
    digits = [service.tokenize(str(n))[0] for n in range(1, 6)]
    for pid in args.qui.split(","):
        text = (ROOT / "exps" / "qualite_jeu" / "prompts" / f"discipline-D1-{pid}.txt").read_text(
            encoding="utf-8")
        print(f"=== {pid}")
        for name, (variant, meaning) in variants(text).items():
            if variant == text and name != "original":
                print(f"  {name} : remplacement sans effet !")
                continue
            tokens = service.tokenize(variant)
            score = service.score(service.context(tokens), [[]], digits, None, CancelToken())[0]
            probs = {meaning[str(n)]: score.get(d, 0.0) for n, d in enumerate(digits, start=1)}
            shown = ", ".join(f"{a} {p:.3f}" for a, p in sorted(probs.items(), key=lambda x: -x[1])
                              if p >= 0.001)
            print(f"  {name:48} {shown}")


if __name__ == "__main__":
    main()
