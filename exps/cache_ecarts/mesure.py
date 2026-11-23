"""Les log-probabilités d'un même texte changent-elles selon l'état du cache
de préfixe ? Mesure sur un serveur SGLang, indépendante du code de jidar ;
voir le README. Usage :
`python exps/cache_ecarts/mesure.py [--url http://localhost:30000] [--etiquette ref]`."""

import argparse
import json
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from ecarts import HEADER, by_distance, compare, row, top_next
from serveur import Server

HERE = Path(__file__).resolve().parent
SPLITS = (64, 512, 1024, 1536, 2048)  # coupures du cache essayées (en tokens)
DISTANCES = (64, 512, 1024)  # tranches de distance à la coupure ; fenêtre glissante : 1 024
STEPS = (256, 40)  # tailles des morceaux quand le cache grandit comme dans une partie


def run_text(server: Server, tokens: list[int], start: int, top: int, load: bool) -> dict:
    """Toutes les variantes sur un texte : la même requête (région mesurée à
    partir de `start`), précédée d'états du cache différents. Rend, par
    variante, le résultat de `Server.score` et le nombre de tokens en cache
    attendu."""
    out: dict[str, dict] = {}

    def measure(label: str, expected: int) -> None:
        result = server.score(tokens, start, top)
        result["expected"] = expected
        out[label] = result

    server.flush()
    measure("froid", 0)
    server.flush()
    measure("froid-bis", 0)
    measure("chaud", start)
    for split in sorted({*SPLITS, start - 200}):
        if 0 < split < start:
            server.flush()
            server.prime(tokens[:split])
            measure(f"coupure-{split}", split)
    for step in STEPS:
        server.flush()
        for end in range(step, start + 1, step):
            server.prime(tokens[:end])
        measure(f"morceaux-{step}", start // step * step)
    if load:
        server.flush()
        with Load(server, tokens):
            measure("charge-froid", 0)
            measure("charge-chaud", start)
    return out


class Load:
    """Quatre générations en continu, sur des extraits du texte qui n'en
    sont pas des préfixes : la requête mesurée partage le serveur avec
    elles, comme en partie (lots, préremplissage par morceaux mêlés)."""

    def __init__(self, server: Server, tokens: list[int]) -> None:
        self.server, self.tokens = server, tokens
        self.stop = threading.Event()
        self.threads = [threading.Thread(target=self.loop, args=(i,)) for i in range(4)]

    def loop(self, i: int) -> None:
        piece = self.tokens[300 + 150 * i: 600 + 250 * i]
        while not self.stop.is_set():
            self.server.generate(piece, max_new_tokens=64, temperature=1.0)

    def __enter__(self) -> "Load":
        for thread in self.threads:
            thread.start()
        time.sleep(1.0)  # que les générations tournent avant la mesure
        return self

    def __exit__(self, *exc) -> None:
        self.stop.set()
        for thread in self.threads:
            thread.join()


def report(name: str, tokens: list[int], start: int, results: dict, decode) -> None:
    reference = results["froid"]
    print(f"\n=== {name} : {len(tokens)} tokens, région mesurée {start}-{len(tokens)}")
    print(HEADER)
    for label, result in results.items():
        cached = f"{result['cached']}/{result['expected']}"
        print(row(label, cached, compare(reference, result)))
    print("  |Δ| moyen selon la distance à la coupure :")
    for label, result in results.items():
        if label.startswith("coupure-"):
            split = int(label.split("-")[1])
            cells = " ; ".join(f"{band} : {mean:.4f} ({n})" for band, n, mean in
                               by_distance(reference, result, start, split, DISTANCES))
            print(f"    {label:22} {cells}")
    print(f"  token suivant, à froid : {top_next(reference['next'], decode)}")
    worst = max(results, key=lambda label: compare(reference, results[label])["next_tv"])
    print(f"  token suivant, {worst} : {top_next(results[worst]['next'], decode)}")


def pooled(texts: dict) -> None:
    """Les écarts de chaque variante sur tous les textes réunis."""
    labels = next(iter(texts.values()))["variantes"].keys()
    print("\n=== Tous les textes réunis (VT fin : moyenne sur les textes)")
    print(HEADER)
    for label in labels:
        pairs = [(t["variantes"]["froid"], t["variantes"][label]) for t in texts.values()
                 if label in t["variantes"]]
        reference = {"actual": [], "top": [], "next": {}}
        other = {"actual": [], "top": [], "next": {}}
        for r, o in pairs:
            reference["actual"] += r["actual"]
            reference["top"] += r["top"]
            other["actual"] += o["actual"]
            other["top"] += o["top"]
        m = compare(reference, other)
        m["next_tv"] = sum(compare(r, o)["next_tv"] for r, o in pairs) / len(pairs)
        print(row(label, f"{len(pairs)} textes", m))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://localhost:30000")
    parser.add_argument("--etiquette", default="", help="nom de la configuration, pour le fichier")
    parser.add_argument("--region", type=int, default=400, help="tokens mesurés en fin de texte")
    parser.add_argument("--top", type=int, default=20, help="log-probabilités gardées par position")
    parser.add_argument("--sans-charge", action="store_true", help="sans les variantes sous charge")
    parser.add_argument("textes", nargs="*", help="fichiers de texte (défaut : textes/*.txt)")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    server = Server(args.url)
    settings = server.settings()
    print("serveur : " + " ; ".join(f"{k}={v}" for k, v in settings.items()))
    paths = [Path(p) for p in args.textes] or sorted((HERE / "textes").glob("*.txt"))
    began = time.monotonic()
    texts = {}
    for path in paths:
        tokens = server.tokenize(path.read_text(encoding="utf-8"))
        start = len(tokens) - args.region
        results = run_text(server, tokens, start, args.top, not args.sans_charge)
        texts[path.stem] = {"tokens": tokens, "debut": start, "variantes": results}
        report(path.stem, tokens, start, results, server.decode)
    pooled(texts)
    print(f"\n({time.monotonic() - began:.0f} s)")
    model = Path(str(settings.get("model_path"))).name
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    name = "-".join(part for part in (stamp, model, args.etiquette) if part)
    target = HERE / "resultats" / f"{name}.json"
    target.parent.mkdir(exist_ok=True)
    payload = {"reglages": settings, "etiquette": args.etiquette, "textes": texts}
    target.write_text(json.dumps(payload), encoding="utf-8")
    print(f"résultats : {target.relative_to(HERE.parent.parent)}")


if __name__ == "__main__":
    main()
