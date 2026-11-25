"""La règle de tokenisation (conception 7.3) : les tokens que le participant
LLM assemble morceau par morceau doivent être ceux que le tokeniseur donnerait
pour le texte entier. Joue une partie de `demos/demo_llm.py` (mêmes options,
après `--`), garde un prompt sur N parmi ceux envoyés au serveur (évaluations
et générations), puis compare chacun à la tokenisation de son texte d'un bloc.

Rapport : la part des prompts conformes, le nombre de tokens qui diffèrent, et
les écarts les plus fréquents, classés : saut de ligne, en-tête (avant le
transcript), autre ; avec le texte de chaque écart, tel que le participant le
découpe et tel que le tokeniseur le découpe.

Usage (relais) : `{"script": "tokenisation/regle.py", "args": ["--tous-les", "20",
"--", "--fiche", "…", "--mj-llm", "--duree", "30"]}`.
"""

import argparse
import collections
import difflib
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "demos")]

import demo_llm  # noqa: E402

from jidar.participants.llm import DATA_DIR  # noqa: E402
from jidar.participants.llm.sheet import ModelSheet  # noqa: E402

RECORDED: list[tuple[str, list[int]]] = []
LOCK = threading.Lock()


def recording_service(every: int):
    """Le service de la démo, qui garde aussi un prompt sur `every`."""

    class Recording(demo_llm.CountingService):
        calls = 0

        def _keep(self, kind: str, tokens: list[int]) -> None:
            with LOCK:
                Recording.calls += 1
                if Recording.calls % every == 0:
                    RECORDED.append((kind, tokens))

        def score(self, context, branches, *rest):
            if branches:
                self._keep("agir", [*context.tokens, *branches[-1]])
            return super().score(context, branches, *rest)

        def generate(self, context, suffix, *rest):
            self._keep("générer", [*context.tokens, *suffix])
            return super().generate(context, suffix, *rest)

    return Recording


def kind_of(before: str, after: str, position: int, head_end: int) -> str:
    if "\n" in before or "\n" in after:
        return "saut de ligne"
    if position < head_end:
        return "en-tête"
    return "autre"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--tous-les", type=int, default=20, help="un prompt sur N")
    parser.add_argument("--exemples", type=int, default=12)
    args, demo_args = parser.parse_known_args()
    if demo_args[:1] == ["--"]:
        demo_args = demo_args[1:]
    sys.stdout.reconfigure(encoding="utf-8")
    demo_llm.CountingService = recording_service(args.tous_les)
    sys.argv = ["demo_llm.py", *demo_args]
    demo_llm.main()

    def option(name: str, default: str) -> str:
        return next((demo_args[i + 1] for i, a in enumerate(demo_args) if a == name), default)

    service = demo_llm.SGLangService(option("--url", "http://localhost:30000"))
    # le gabarit découvert, comme le participant : l'adaptateur apprend les tokens
    # spéciaux que le serveur ne reconnaît pas écrits en texte (Mistral)
    sheet = ModelSheet.load(option("--fiche", str(DATA_DIR / "modeles" / "gemma-4-26b-a4b.toml")))
    service.chat_skeleton(sheet.template_options, sheet.end_token, sheet.reply_suffix)
    print(f"\n=== Règle de tokenisation : {len(RECORDED)} prompts gardés")
    conform = 0
    total_diff = 0
    kinds: collections.Counter = collections.Counter()
    examples: collections.Counter = collections.Counter()
    for kind, tokens in RECORDED:
        text = service.detokenize(tokens)
        whole = service.tokenize(text)
        if whole == tokens:
            conform += 1
            continue
        marker = text.find("<transcript>")
        if marker < 0:
            marker = text.find("Transcript de la partie")
        head_end = len(service.tokenize(text[:marker])) if marker >= 0 else 0
        matcher = difflib.SequenceMatcher(None, tokens, whole, autojunk=False)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == "equal":
                continue
            total_diff += max(i2 - i1, j2 - j1)
            ours = [service.detokenize([t]) for t in tokens[i1:i2]]
            theirs = [service.detokenize([t]) for t in whole[j1:j2]]
            category = kind_of("".join(ours), "".join(theirs), i1, head_end)
            kinds[category] += 1
            examples[(category, " | ".join(map(repr, ours)), " | ".join(map(repr, theirs)))] += 1
    n = len(RECORDED)
    print(f"conformes : {conform} sur {n} ; tokens qui diffèrent : "
          f"{total_diff / max(1, n - conform):.1f} en moyenne par prompt non conforme")
    print("écarts par cause : " + ", ".join(f"{k} {v}" for k, v in kinds.most_common()))
    print("\nécarts les plus fréquents (participant -> tokeniseur, nombre) :")
    for (category, ours, theirs), count in examples.most_common(args.exemples):
        print(f"  [{category}] {ours}  ->  {theirs}  ({count})")


if __name__ == "__main__":
    main()
