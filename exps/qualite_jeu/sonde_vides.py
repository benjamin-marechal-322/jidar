"""Ce que le modèle voudrait écrire là où le participant a produit une parole
vide : reprend, dans un journal de `demos/demo_llm.py --journal`, les débuts de
parole restés vides (réponse sans lettre), et demande au serveur SGLang les
meilleurs tokens suivants, sans contrainte de caractères.

Usage (relais) : `{"script": "qualite_jeu/sonde_vides.py", "args": ["JOURNAL", "--n", "8"]}`.
"""

import argparse
import json
import math
import re
import sys
import urllib.request
from pathlib import Path

LETTERS = re.compile(r"[^\s.…,;:!?'\"«»\-–—]")


def post(url: str, path: str, body: dict):
    request = urllib.request.Request(url + path, json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.loads(response.read())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("journal", type=Path)
    parser.add_argument("--url", default="http://localhost:30000")
    parser.add_argument("--n", type=int, default=8, help="débuts vides examinés")
    parser.add_argument("--top", type=int, default=10)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    rows = [json.loads(line) for line in args.journal.open(encoding="utf-8")]
    empty = [r for r in rows if "kind" not in r and r["prompt"].rstrip().endswith("parle]")
             and not LETTERS.search(r["text"])]
    print(f"{len(empty)} débuts de parole vides ; examinés : {min(args.n, len(empty))}\n")
    for row in empty[: args.n]:
        tokens = post(args.url, "/tokenize", {"prompt": row["prompt"],
                                              "add_special_tokens": False})["tokens"]
        out = post(args.url, "/generate", {
            "input_ids": tokens,
            "sampling_params": {"max_new_tokens": 1, "temperature": 0.0},
            "return_logprob": True,
            "top_logprobs_num": args.top,
        })
        best = out["meta_info"]["output_top_logprobs"][0]
        texts = []
        for item in best:
            text = post(args.url, "/detokenize", {"tokens": [item[1]],
                                                  "skip_special_tokens": False})
            texts.append(text if isinstance(text, str) else text.get("text"))
        tail = row["prompt"][-60:].replace("\n", "⏎")
        print(f"{row['participant']} (produit {row['text']!r}) … {tail}")
        print("   " + "  ".join(f"{t!r} {math.exp(item[0]):.2f}" for t, item in zip(texts, best)))


if __name__ == "__main__":
    main()
