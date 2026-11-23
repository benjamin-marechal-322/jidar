"""La distribution du token suivant change-t-elle selon l'état du cache de
préfixe ? Mesure sur un serveur SGLang, indépendante du code de jidar ; voir
le README. Usage :
`python exps/cache_ecarts/mesure.py [--url http://localhost:30000] [--etiquette ref]`."""

import argparse
import json
import sys
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from ecarts import HEADER, by_distance, compare, row, top_next
from serveur import Server, connect

HERE = Path(__file__).resolve().parent
SPLITS = (64, 512, 1024, 2048)  # coupures fixes du cache (en tokens)
BEFORE = (200, 40)  # coupures à tant de tokens avant la position mesurée
STEP = 40  # taille des morceaux quand le cache grandit comme dans une partie
DISTANCES = (64, 512, 1024)  # tranches de distance à la coupure ; fenêtre glissante : 1 024


class Text:
    """Un texte et ses positions mesurées : la requête d'une position est le
    texte coupé là ; la dernière est le texte entier (la décision, pour un
    prompt de jidar)."""

    def __init__(self, tokens: list[int], region: int, count: int) -> None:
        self.tokens = tokens
        size = len(tokens)
        self.positions = [size - region + i * region // count for i in range(count)] + [size]

    def follow(self, position: int) -> int | None:
        return self.tokens[position] if position < len(self.tokens) else None


def sweep(server: Server, text: Text, top: int, before: Callable[[int], int]) -> dict:
    """Mesure chaque position après `before(position)`, qui prépare le cache
    et rend le nombre de tokens qu'on attend en cache."""
    out = {"positions": [], "expected": [], "cached": [], "actual": [], "top": []}
    for position in text.positions:
        expected = before(position)
        result = server.next_token(text.tokens[:position], text.follow(position), top)
        if position == len(text.tokens):
            out["next"] = result["top"]
            out["next_cached"], out["next_expected"] = result["cached"], expected
            continue
        out["positions"].append(position)
        out["expected"].append(expected)
        for key in ("cached", "actual", "top"):
            out[key].append(result[key])
    return out


def run_text(server: Server, text: Text, top: int, load: bool) -> dict:
    """Toutes les variantes sur un texte : seules changent les requêtes qui
    précèdent chaque mesure, donc l'état du cache."""
    tokens = text.tokens
    out: dict[str, dict] = {}

    def cold(position: int) -> int:
        server.flush()
        return 0

    def warm(position: int) -> int:
        server.flush()
        return kept(position)

    def kept(position: int) -> int:
        """Sans vider le cache : SGLang refuse de le vider pendant que
        d'autres requêtes tournent."""
        server.prime(tokens[:position])
        return position - 1  # le dernier token est toujours recalculé

    def fixed(split: int) -> Callable[[int], int]:
        def before(position: int) -> int:
            server.flush()
            server.prime(tokens[:split])
            return split
        return before

    def relative(gap: int) -> Callable[[int], int]:
        def before(position: int) -> int:
            server.flush()
            server.prime(tokens[:position - gap])
            return position - gap
        return before

    out["froid"] = sweep(server, text, top, cold)
    out["froid-bis"] = sweep(server, text, top, cold)
    out["chaud"] = sweep(server, text, top, warm)
    for split in SPLITS:
        if split < text.positions[0]:
            out[f"coupure-{split}"] = sweep(server, text, top, fixed(split))
    for gap in BEFORE:
        out[f"avant-{gap}"] = sweep(server, text, top, relative(gap))
    out[f"morceaux-{STEP}"] = grown(server, text, top)
    if load:
        with Load(server, tokens):
            out["charge-chaud"] = sweep(server, text, top, kept)
    out["entrees"] = inputs(server, text, top)
    return out


def grown(server: Server, text: Text, top: int) -> dict:
    """Le cache grandit par morceaux de STEP tokens, sans jamais être vidé,
    les mesures s'intercalant dans l'ordre : comme le contexte d'un
    participant pendant une partie."""
    server.flush()
    state = {"cached": 0}

    def before(position: int) -> int:
        for end in range(state["cached"] // STEP * STEP + STEP, position, STEP):
            server.prime(text.tokens[:end])
            state["cached"] = end
        expected, state["cached"] = state["cached"], position
        return expected

    return sweep(server, text, top, before)


def inputs(server: Server, text: Text, top: int) -> dict:
    """Les mêmes distributions, lues dans les log-probabilités d'entrée d'une
    seule requête à froid sur le texte entier : contrôle de ce chemin de
    SGLang, qui devrait donner les mêmes valeurs que `froid`."""
    server.flush()
    start = text.positions[0] - 1  # SGLang ne donne rien pour la première position
    result = server.score(text.tokens, start, top)
    index = [p - start for p in text.positions[:-1]]
    return {"positions": text.positions[:-1], "expected": [0] * len(index),
            "cached": [result["cached"]] * len(index),
            "actual": [result["actual"][i] for i in index],
            "top": [result["top"][i] for i in index],
            "next": result["next"], "next_cached": result["cached"], "next_expected": 0}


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
            self.server.complete(piece, max_new_tokens=64, temperature=1.0)

    def __enter__(self) -> "Load":
        for thread in self.threads:
            thread.start()
        time.sleep(1.0)  # que les générations tournent avant la mesure
        return self

    def __exit__(self, *exc) -> None:
        self.stop.set()
        for thread in self.threads:
            thread.join()


def cache_cell(result: dict) -> str:
    """Tokens en cache constatés / attendus : la valeur commune, ou le
    nombre de requêtes où ils diffèrent."""
    pairs = list(zip(result["cached"], result["expected"]))
    off = sum(c != e for c, e in pairs)
    if off:
        return f"{off} écarts"
    values = {c for c, _ in pairs}
    return f"{values.pop()}" if len(values) == 1 else "conforme"


def report(name: str, text: Text, results: dict, decode) -> None:
    reference = results["froid"]
    positions = reference["positions"]
    print(f"\n=== {name} : {len(text.tokens)} tokens ; {len(positions)} positions "
          f"de {positions[0]} à {positions[-1]}, puis le texte entier")
    print(HEADER)
    for label, result in results.items():
        print(row(label, cache_cell(result), compare(reference, result)))
    if "charge-chaud" in results:
        noise = compare(results["chaud"], results["charge-chaud"])
        print(row("charge-chaud/chaud", "", noise) + "   (même état du cache, sous charge)")
    print("  |Δ| moyen selon la distance à la coupure :")
    for label, result in results.items():
        if label.startswith("coupure-"):
            split = int(label.split("-")[1])
            cells = " ; ".join(f"{band} : {mean:.4f} ({n})" for band, n, mean in
                               by_distance(reference, result, split, DISTANCES))
            print(f"    {label:22} {cells}")
    print(f"  décision, à froid : {top_next(reference['next'], decode)}")
    others = [label for label in results if label != "entrees"]
    worst = max(others, key=lambda label: compare(reference, results[label])["next_tv"])
    print(f"  décision, {worst} : {top_next(results[worst]['next'], decode)}")


def pooled(texts: dict) -> None:
    """Les écarts de chaque variante sur tous les textes réunis."""
    labels = next(iter(texts.values()))["variantes"].keys()
    print("\n=== Tous les textes réunis (VT fin : moyenne sur les textes)")
    print(HEADER)
    for label in labels:
        pairs = [(t["variantes"]["froid"], t["variantes"][label]) for t in texts.values()
                 if label in t["variantes"]]
        reference = {"actual": [], "top": []}
        other = {"actual": [], "top": []}
        for r, o in pairs:
            for key in ("actual", "top"):
                reference[key] += r[key]
                other[key] += o[key]
        reference["next"] = other["next"] = {}
        m = compare(reference, other)
        m["next_tv"] = sum(compare(r, o)["next_tv"] for r, o in pairs) / len(pairs)
        print(row(label, f"{len(pairs)} textes", m))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://localhost:30000")
    parser.add_argument("--etiquette", default="", help="nom de la configuration, pour le fichier")
    parser.add_argument("--region", type=int, default=400, help="fin de texte où l'on mesure")
    parser.add_argument("--positions", type=int, default=40, help="positions mesurées par texte")
    parser.add_argument("--top", type=int, default=20, help="log-probabilités gardées par position")
    parser.add_argument("--sans-charge", action="store_true", help="sans la variante sous charge")
    parser.add_argument("--recits", action="store_true",
                        help="les récits du modèle servi (textes/<modèle>/*-recit.txt)")
    parser.add_argument("textes", nargs="*", help="fichiers de texte (défaut : textes/*.txt)")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    server = connect(args.url)
    settings = server.settings()
    print("serveur : " + " ; ".join(f"{k}={v}" for k, v in settings.items()))
    if args.recits:
        paths = sorted((HERE / "textes" / server.model()).glob("*-recit.txt"))
        if not paths:
            sys.exit(f"pas de récits pour {server.model()} : lancer generer_textes.py")
    else:
        paths = [Path(p) for p in args.textes] or sorted((HERE / "textes").glob("*.txt"))
    began = time.monotonic()
    texts = {}
    for path in paths:
        text = Text(server.tokenize(path.read_text(encoding="utf-8")), args.region,
                    args.positions)
        results = run_text(server, text, args.top, not args.sans_charge)
        texts[path.stem] = {"tokens": text.tokens, "positions": text.positions,
                            "variantes": results}
        report(path.stem, text, results, server.decode)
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
