"""Ce que coûte l'enregistrement d'une partie au serveur (conception 8).

L'enregistrement demande au service, à chaque évaluation, les 20 tokens les
plus probables (`top_logprobs_num`), et son fil détokenise sans cesse des
bouts de prompts (deux petites requêtes par sortie, une entière de loin en
loin). Une partie réelle à 5 LLM enregistrée a été très lente (10 s de jeu
en 1182 s, 2,5 s par évaluation) : ce script mesure, sur le serveur lancé,

1. la latence d'une évaluation de lot (P participants en même temps, M fins
   chacun, une fin de tronc nouvelle à chaque tour, comme une partie), sans
   et avec `top_logprobs_num`, en alternance ;
2. la latence des détokenisations (un token, cent tokens, le prompt entier) ;
3. la latence des mêmes évaluations pendant qu'un fil détokenise sans arrêt,
   comme celui de l'enregistrement.

Usage : `python exps/cout_enregistrement/mesure.py [--tokens 6000,30000]`.
"""

import argparse
import statistics
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src")]

from jidar.inference import CancelToken, SGLangService  # noqa: E402

DATA = ROOT / "data"
NAMES = ["Vera", "Yoko", "Zorro", "Xéna", "Walter"]


def base_text() -> str:
    parts = [p.read_text(encoding="utf-8") for p in sorted((DATA / "consignes").glob("*.md"))]
    parts.append((DATA / "profils.md").read_text(encoding="utf-8"))
    parts += [p.read_text(encoding="utf-8") for p in sorted((DATA / "scenarios").glob("*.md"))]
    return "\n\n".join(parts)


def trunk(service: SGLangService, name: str, size: int) -> list[int]:
    """Un tronc d'environ `size` tokens, propre au participant."""
    text = f"Tu es {name}.\n\n" + base_text()
    tokens = service.tokenize(text)
    while len(tokens) < size:
        tokens = tokens + tokens
    return tokens[:size]


def lot(service, tokens, digits, round_: int, name: str, m: int) -> float:
    """Une évaluation : la fin du tronc nouvelle (le tour), puis M fins."""
    head = tokens + service.tokenize(f"\n[{name} parle] tour {round_}, la suite du récit")
    branches = [service.tokenize(f" mot{k}\n<agir> {name}, à cet instant :\n1. Ne rien faire"
                                 f"\n2. Prendre la parole\nRéponds par un seul chiffre.\n")
                for k in range(m)]
    start = time.perf_counter()
    service.score(service.context(head), branches, digits, None, CancelToken())
    return time.perf_counter() - start


def rounds(services, troncs, digits, reps, m, label, offset):
    """`reps` tours ; à chaque tour, les P participants évaluent en même
    temps, une fois sans les tokens les plus probables, une fois avec."""
    times = {k: [] for k in services}
    with ThreadPoolExecutor(len(troncs)) as pool:
        for r in range(reps):
            for k in (sorted(services) if r % 2 == 0 else sorted(services, reverse=True)):
                service = services[k]
                futures = [pool.submit(lot, service, t, digits, offset + 2 * r + k, n, m)
                           for n, t in troncs.items()]
                times[k] += [f.result() for f in futures]
    for k, values in sorted(times.items()):
        print(f"  {label}, top_logprobs_num={k:2d} : méd {statistics.median(values) * 1000:7.0f} ms"
              f"  max {max(values) * 1000:7.0f} ms  ({len(values)} évaluations)", flush=True)


def detokenize_times(service, tokens) -> None:
    for label, chunk, n in (("1 token", tokens[:1], 50), ("100 tokens", tokens[-100:], 50),
                            (f"{len(tokens)} tokens", tokens, 10)):
        values = []
        for _ in range(n):
            start = time.perf_counter()
            service.detokenize(chunk)
            values.append(time.perf_counter() - start)
        print(f"  détokeniser {label:>12s} : méd {statistics.median(values) * 1000:7.1f} ms"
              f"  max {max(values) * 1000:7.1f} ms", flush=True)


def hammer(service, tokens, stop: threading.Event, counter: list) -> None:
    """Le fil d'enregistrement : deux petites détokenisations par sortie, et
    le prompt entier une fois sur cinquante."""
    n = 0
    while not stop.is_set():
        service.detokenize(tokens[-104:])
        service.detokenize(tokens[-108:])
        n += 1
        if n % 50 == 0:
            service.detokenize(tokens)
        counter[0] = n


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://localhost:30000")
    parser.add_argument("--tokens", default="6000,30000")
    parser.add_argument("--participants", type=int, default=5)
    parser.add_argument("-m", type=int, default=3, help="fins par évaluation")
    parser.add_argument("--reps", type=int, default=6)
    args = parser.parse_args()
    services = {0: SGLangService(args.url), 20: SGLangService(args.url, top_logprobs=20)}
    service = services[0]
    digits = [service.tokenize(str(n))[0] for n in range(1, 10)]
    for size in [int(s) for s in args.tokens.split(",")]:
        print(f"=== Troncs de {size} tokens, {args.participants} participants, "
              f"{args.m} fins ===", flush=True)
        troncs = {n: trunk(service, n, size) for n in NAMES[: args.participants]}
        rounds(services, troncs, digits, 1, args.m, "mise en cache", 0)  # troncs froids
        rounds(services, troncs, digits, args.reps, args.m, "évaluations", 100)
        detokenize_times(service, troncs[NAMES[0]])
        stop, counter = threading.Event(), [0]
        worker = threading.Thread(target=hammer, args=(service, troncs[NAMES[0]], stop, counter))
        worker.start()
        start = time.perf_counter()
        rounds(services, troncs, digits, args.reps, args.m, "pendant les détokenisations", 200)
        stop.set()
        worker.join()
        rate = counter[0] / (time.perf_counter() - start)
        print(f"  (fil de détokenisation : {rate:.0f} sorties par seconde)", flush=True)


if __name__ == "__main__":
    main()
