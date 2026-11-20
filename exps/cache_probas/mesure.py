"""Les probabilités rendues dépendent-elles de l'état du cache de préfixe, ou
de la charge du serveur ? Voir le README. Usage :
`python exps/cache_probas/mesure.py [--url http://localhost:30000]`."""

import argparse
import math
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sglang_verifs"))
from verifs import Client  # noqa: E402

QUESTION = "Choisis un chiffre entre 1 et 5. Réponds par un seul chiffre."
NAMES = ["Alice", "Benjamin", "Charlie", "Zorro", "Yoko", "Xéna"]
PLACES = ["la taverne", "le port", "la forêt", "le marché", "la tour", "le pont"]
ACTIONS = ["observe la foule", "compte ses pièces", "écoute la pluie",
           "cherche un passage", "répare une lanterne", "attend un signal"]


def long_context() -> str:
    """Un contexte d'environ 2 500 tokens : plus qu'un morceau de préremplissage (2 048)."""
    lines = []
    for i in range(130):
        lines.append(f"Ligne {i} : {NAMES[i % 6]}, près de {PLACES[(i * 5) % 6]}, "
                     f"{ACTIONS[(i * 7) % 6]}.")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://localhost:30000")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    client = Client(args.url)
    digits = [client.tokenize(str(d))[0] for d in range(1, 6)]
    context = long_context()
    prompts = {
        "court": client.render([{"role": "user", "content": QUESTION}], True),
        "long": client.render([{"role": "user", "content": context + "\n\n" + QUESTION}], True),
    }
    prefixes = {  # préfixe commun, sans la question : pour un cache partiel
        "court": client.render([{"role": "user", "content": "Choisis"}], False)[:4],
        "long": client.render([{"role": "user", "content": context}], False)[:-3],
    }
    reference: dict[str, list[float]] = {}

    def flush() -> None:
        print(f"  (vidage du cache : {str(client.request('POST', '/flush_cache'))[:60]!r})")

    def score(name: str, label: str) -> None:
        out = client.generate(prompts[name], {"max_new_tokens": 1, "temperature": 0.0},
                              return_logprob=True, token_ids_logprob=digits)
        meta = out["meta_info"]
        items = (meta.get("output_token_ids_logprobs") or [[]])[0]
        logprobs = [item[0] for item in items]
        probs = " ".join(f"{math.exp(lp):.4f}" for lp in logprobs)
        ref = reference.setdefault(name, logprobs)
        gap = max(abs(a - b) for a, b in zip(logprobs, ref))
        print(f"{name:5} {label:28} en cache {meta.get('cached_tokens')}/{len(prompts[name])} ; "
              f"p(1..5) = {probs} ; écart max des log-probas à la 1re mesure {gap:.4f}",
              flush=True)

    def warm(name: str) -> None:
        client.generate(prefixes[name], {"max_new_tokens": 1, "temperature": 0.0})

    def load(stop: threading.Event, seed: int) -> None:
        while not stop.is_set():
            text = f"Raconte une histoire n° {seed} sur {NAMES[seed % 6]}."
            ids = client.render([{"role": "user", "content": text}], True)
            client.generate(ids, {"max_new_tokens": 64, "temperature": 1.0})

    info = client.request("GET", "/server_info")
    keys = ("kv_cache_dtype", "attention_backend", "chunked_prefill_size", "page_size",
            "enable_deterministic_inference", "disable_radix_cache", "sampling_backend")
    print("serveur : " + " ; ".join(f"{k}={info.get(k)}" for k in keys))

    for name in ("court", "long"):
        print(f"\n=== {name} : {len(prompts[name])} tokens")
        for round_ in range(3):
            flush()
            score(name, f"à froid ({round_ + 1})")
            for i in range(3):
                score(name, f"préfixe en cache ({i + 1})")
        for round_ in range(2):
            flush()
            warm(name)
            score(name, f"cache partiel ({round_ + 1})")
            score(name, "puis préfixe en cache")
        stop = threading.Event()
        workers = [threading.Thread(target=load, args=(stop, s)) for s in range(8)]
        for worker in workers:
            worker.start()
        try:
            for i in range(4):
                score(name, f"8 générations en cours ({i + 1})")
        finally:
            stop.set()
            for worker in workers:
                worker.join()
        score(name, "seul, préfixe en cache")


if __name__ == "__main__":
    main()
