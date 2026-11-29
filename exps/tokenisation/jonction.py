"""Effet des coupures de tokens du participant LLM sur ce que répond le modèle :
la jonction entre les consignes et la suite du gabarit (Muse Glimmer écrit
« \\n\\nReasoning strength… » juste après le message système, et le serveur
soude alors un point final et « \\n\\n » en un seul token, « .\\n\\n », quand le
participant en fait deux), et plus largement la tokenisation par morceaux.

Pour les situations de `exps/qualite_jeu/discipline.py`, le vrai participant
construit ses prompts (question `<agir>` à la dernière frontière ; prompt de
parole du MJ quand la situation en génère) ; trois versions sont évaluées :

- A : les tokens du participant (deux fois : A et A', pour le bruit propre au
  serveur) ;
- J : la même, l'en-tête (consignes, gabarit, profil) tokenisé d'un bloc ;
- C : le prompt entier tokenisé d'un bloc (transcript compris).

Mesures : écart des probabilités des actions (renormalisées sur les actions
proposées : variation totale, et plus grand écart de log-probabilité), et,
pour la parole, variation totale sur les 20 meilleurs premiers tokens ; avec,
pour chaque version, le nombre de tokens qui diffèrent de A.

Usage (relais) : `{"script": "tokenisation/jonction.py", "args": ["--fiche", ...]}`.
"""

import argparse
import dataclasses
import difflib
import json
import math
import statistics
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "exps" / "qualite_jeu")]

import discipline  # noqa: E402

from jidar.inference import SGLangService  # noqa: E402
from jidar.participants.llm import DATA_DIR, DEFAULT_SETTINGS, ModelSheet  # noqa: E402


def post(url: str, path: str, body: dict):
    request = urllib.request.Request(url + path, json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=300) as response:
        return json.loads(response.read())


def next_token(url: str, tokens: list[int], candidates: list[int]) -> tuple[dict, dict]:
    """Les log-probabilités des candidats, et des 20 meilleurs tokens."""
    out = post(url, "/generate", {
        "input_ids": tokens,
        "sampling_params": {"max_new_tokens": 1, "temperature": 0.0},
        "return_logprob": True, "top_logprobs_num": 20,
        "token_ids_logprob": candidates or None,
    })
    meta = out["meta_info"]
    top = {item[1]: item[0] for item in meta["output_top_logprobs"][0]}
    chosen = {item[1]: item[0] for item in (meta.get("output_token_ids_logprobs") or [[]])[0]
              if item[0] is not None}
    return chosen, top


def tv(a: dict, b: dict) -> float:
    keys = set(a) | set(b)
    return 0.5 * sum(abs(a.get(k, 0.0) - b.get(k, 0.0)) for k in keys)


def normalized(logprobs: dict) -> dict:
    total = sum(math.exp(v) for v in logprobs.values()) or 1.0
    return {k: math.exp(v) / total for k, v in logprobs.items()}


def differing(a: list[int], b: list[int]) -> int:
    """Tokens de `b` hors des blocs communs avec `a`."""
    blocks = difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks()
    return len(b) - sum(block.size for block in blocks)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://localhost:30000")
    parser.add_argument("--fiche", default=str(DATA_DIR / "modeles" / "gemma-4-26b-a4b.toml"))
    parser.add_argument("--consignes", default="")
    parser.add_argument("--profils", default="")
    parser.add_argument("--reglages", default=str(DEFAULT_SETTINGS))
    parser.add_argument("--seule", default="", help="préfixe d'une situation (D1…)")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    sheet = ModelSheet.load(args.fiche, args.reglages)
    if args.consignes:
        sheet = dataclasses.replace(sheet, consignes=Path(args.consignes).resolve())
    if args.profils:
        sheet = dataclasses.replace(sheet, profiles=Path(args.profils).resolve())
    service = SGLangService(args.url)
    tokenize = service.tokenize
    print(f"Fiche : {Path(args.fiche).name} ; consignes : {sheet.consignes.name} ; "
          f"forme : {sheet.agir_form}\n")
    rows = {"agir": [], "parler": []}
    for situation in discipline.SITUATIONS:
        if situation.timed or (args.seule and not situation.name.startswith(args.seule)):
            continue
        for pid in situation.asked:
            person = next(p for p in discipline.PEOPLE if p.id == pid)
            llm = discipline.make(person, service, sheet, sheet.profiles, 1)
            operations = situation.operations
            for operation in operations(pid) if callable(operations) else operations:
                llm.apply(operation)
            event = len(llm.replica) - 1
            boundary = llm.replica.event(event).duration_ticks
            tokens, options = llm.question(event, boundary)
            prompts = [("agir", tokens, llm.action_tokens[: len(options)])]
            if situation.generate and person.role is discipline.ParticipantRole.GAME_MASTER:
                prompts.append(("parler", llm.speech_prompt(), []))
            head = llm._builder._head
            for kind, a, digits in prompts:
                assert a[: len(head)] == head
                j = [*tokenize(service.detokenize(head)), *a[len(head):]]
                c = tokenize(service.detokenize(a))
                results = {name: next_token(args.url, toks, digits)
                           for name, toks in (("A", a), ("A'", a), ("J", j), ("C", c))}
                line = {"situation": situation.name.split()[0], "qui": pid,
                        "diff_J": differing(a, j), "diff_C": differing(a, c)}
                base_chosen, base_top = results["A"]
                for name in ("A'", "J", "C"):
                    chosen, top = results[name]
                    if kind == "agir":
                        pa, pb = normalized(base_chosen), normalized(chosen)
                        line[f"tv_{name}"] = tv(pa, pb)
                        line[f"dlog_{name}"] = max(abs(base_chosen[k] - chosen[k])
                                                   for k in base_chosen if k in chosen)
                    else:
                        line[f"tv_{name}"] = tv({k: math.exp(v) for k, v in base_top.items()},
                                                {k: math.exp(v) for k, v in top.items()})
                rows[kind].append(line)
                print(json.dumps(line, ensure_ascii=False))
                if kind == "parler":  # les meilleurs premiers tokens, par version
                    for name in ("A", "J", "C"):
                        best = sorted(results[name][1].items(), key=lambda x: -x[1])[:6]
                        shown = "  ".join(f"{service.detokenize([t])!r} {math.exp(v):.2f}"
                                          for t, v in best)
                        print(f"    {name} : {shown}")
    for kind, lines in rows.items():
        if not lines:
            continue
        print(f"\n=== {kind} : {len(lines)} prompts")
        for name in ("A'", "J", "C"):
            tvs = [line[f"tv_{name}"] for line in lines]
            extra = ""
            if kind == "agir":
                dl = [line[f"dlog_{name}"] for line in lines]
                extra = f" ; écart de log-probabilité max : moyen {statistics.fmean(dl):.3f}"
            diff = "" if name == "A'" else (
                f" ; tokens qui diffèrent de A : "
                f"{statistics.fmean(line['diff_' + name[0]] for line in lines):.1f} en moyenne")
            print(f"  {name:3} : variation totale moyenne {statistics.fmean(tvs):.4f}, "
                  f"max {max(tvs):.4f}{extra}{diff}")


if __name__ == "__main__":
    main()
