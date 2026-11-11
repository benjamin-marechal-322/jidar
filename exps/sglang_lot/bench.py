"""Mesure de la tenue d'un serveur SGLang face aux requêtes d'un lot (spec III.2).

Le scénario reproduit la charge de la phase 4a : P participants LLM, chacun avec son propre
contexte (le tronc) ; à chaque lot, chaque participant envoie M requêtes qui ne diffèrent que
par la fin (le texte du lot jusqu'au tick k, puis la consigne `<act>`), et dont on ne veut
que la probabilité des numéros d'action pour le premier token de réponse.

Trois façons d'envoyer un lot sont comparées :

- `texte`   : une requête HTTP par branche, prompt en texte (le serveur retokenise tout) ;
- `tokens`  : une requête HTTP par branche, prompt en numéros de tokens ;
- `groupe`  : une seule requête HTTP par participant, contenant ses M branches en tokens.

Mesures, pour chaque taille de tronc :

- temps de mise en cache d'un tronc froid ;
- latence d'un lot (toutes les réponses des P participants), par mode ;
- part du prompt effectivement servie par le cache (`cached_tokens`) ;
- latence d'un lot pendant qu'un participant génère ;
- délai avant le premier token et débit d'une génération seule ;
- présence des troncs en cache à la fin (les P contextes tiennent-ils en mémoire ?).

Le script n'utilise que la bibliothèque standard ; il tokenise par l'endpoint `/tokenize`
du serveur. Usage : `python exps/sglang_lot/bench.py --url http://localhost:30000`.
"""

from __future__ import annotations

import argparse
import http.client
import json
import math
import random
import re
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

# ---------------------------------------------------------------------------
# Client HTTP minimal (une connexion persistante par fil)
# ---------------------------------------------------------------------------


class Client:
    def __init__(self, url: str, timeout: float) -> None:
        parsed = urlparse(url)
        self._host = parsed.hostname or "localhost"
        self._port = parsed.port or 80
        self._timeout = timeout
        self._local = threading.local()

    def _connection(self) -> http.client.HTTPConnection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = http.client.HTTPConnection(self._host, self._port, timeout=self._timeout)
            self._local.conn = conn
        return conn

    def _reset(self) -> None:
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            conn.close()
        self._local.conn = None

    def request(self, method: str, path: str, body: dict | None = None):
        data = None if body is None else json.dumps(body).encode()
        headers = {"Content-Type": "application/json"} if data is not None else {}
        for attempt in range(2):
            conn = self._connection()
            try:
                conn.request(method, path, body=data, headers=headers)
                response = conn.getresponse()
                payload = response.read()
            except (http.client.HTTPException, ConnectionError, OSError):
                self._reset()
                if attempt:
                    raise
                continue
            if response.status >= 400:
                raise RuntimeError(f"{method} {path} : HTTP {response.status} : {payload[:500]!r}")
            if not payload:
                return None
            try:
                return json.loads(payload)
            except json.JSONDecodeError:
                return payload.decode(errors="replace")  # `/flush_cache` répond en texte
        raise AssertionError("inatteignable")

    def stream(self, path: str, body: dict):
        """Itère sur les objets JSON d'une réponse en flux (`data: {...}`)."""
        conn = http.client.HTTPConnection(self._host, self._port, timeout=self._timeout)
        try:
            conn.request(
                "POST", path, body=json.dumps(body).encode(),
                headers={"Content-Type": "application/json"},
            )
            response = conn.getresponse()
            if response.status >= 400:
                detail = response.read()[:500]
                raise RuntimeError(f"POST {path} : HTTP {response.status} : {detail!r}")
            for raw in response:
                line = raw.decode().strip()
                if not line.startswith("data:"):
                    continue
                chunk = line[len("data:"):].strip()
                if chunk == "[DONE]":
                    return
                yield json.loads(chunk)
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# Contenu synthétique
# ---------------------------------------------------------------------------

HEADER = (
    "Tu simules un joueur dans une partie de jeu de rôle sur table. Le contexte est le "
    "transcript de la partie. Il se termine par une tâche : <generate> pour dire la suite "
    "de ta locution, <act> pour choisir ton action à cet instant parmi les numéros proposés.\n\n"
)

# Convention du projet : humains en début d'alphabet, LLM en fin.
HUMANS = ["Alice", "Benjamin", "Charlie"]
LLMS = ["Zorro", "Yoko", "Xéna", "Walter", "Vera"]
PEOPLE = HUMANS + LLMS
WORDS = (
    "le la les un une des dragon épée taverne porte couloir torche ombre sort grimoire "
    "garde marchand forêt rivière pont château tour clé coffre piège trésor nuit lune "
    "silence bruit pas voix regard main armure bouclier arc flèche potion carte route "
    "village roi reine prêtre voleur mage guerrier elfe nain orque loup corbeau pierre "
    "je tu il elle nous vous ils regarde avance recule écoute attends prends ouvre ferme "
    "lance cherche trouve sens entends pense crois sais veux peux dois vite doucement "
    "derrière devant sous sur dans vers près loin encore déjà jamais toujours peut-être"
).split()

LOCUTION = (
    "Je lance un sort d'invocation de lumière vers le fond du couloir, puis je recule "
    "doucement derrière Benjamin en gardant une main sur mon grimoire. Si quelque chose "
    "bouge dans l'ombre, je préviens tout le monde et je prépare un second sort, plus "
    "puissant, au cas où le dragon ne serait pas aussi endormi que le prétend le marchand. "
)


def transcript_lines(seed: int):
    """Lignes de transcript pseudo-aléatoires, différentes pour chaque participant."""
    rng = random.Random(seed)
    while True:
        if rng.random() < 0.2:
            yield f"[Silence {rng.randint(1, 60) / 10:.1f} s]\n"
            continue
        who = rng.choice(PEOPLE)
        words = " ".join(rng.choice(WORDS) for _ in range(rng.randint(5, 40)))
        yield f"[{who} parle] {words[0].upper()}{words[1:]}.\n"


def ticks(text: str) -> list[int]:
    """Positions de fin des ticks : morceaux de 3 lettres au plus, espaces rattachées."""
    ends = []
    for match in re.finditer(r"\s*\S+", text):
        start, end = match.span()
        word_start = start + len(match.group()) - len(match.group().lstrip())
        pos = word_start
        while pos < end:
            pos = min(pos + 3, end)
            ends.append(pos)
    return ends


@dataclass
class Participant:
    name: str
    trunk_text: str
    trunk_ids: list[int]


# ---------------------------------------------------------------------------
# Le banc d'essai
# ---------------------------------------------------------------------------

ACTIONS = ["1", "2", "3"]


@dataclass
class Bench:
    client: Client
    m: int
    participants: int
    log: list = field(default_factory=list)

    def tokenize(self, text: str) -> list[int]:
        out = self.client.request(
            "POST", "/tokenize", {"prompt": text, "add_special_tokens": False}
        )
        return out["tokens"]

    def build_participant(self, index: int, size: int) -> Participant:
        name = LLMS[index % len(LLMS)]
        if index >= len(LLMS):  # contexte supplémentaire (reconstruction, par exemple)
            name += f" {index // len(LLMS) + 1}"
        lines = transcript_lines(seed=1000 * size + index)
        text = HEADER
        # Estimation grossière puis ajustement par tokenisation réelle.
        while True:
            count = len(self.tokenize(text))
            if count >= size:
                break
            missing = size - count
            chunk = []
            while sum(len(line) for line in chunk) < max(200, missing * 3):
                chunk.append(next(lines))
            text += "".join(chunk)
        ids = self.tokenize(text)
        return Participant(name, text, ids)

    def action_ids(self) -> list[int]:
        ids = []
        for action in ACTIONS:
            tokens = self.tokenize(action)
            if len(tokens) != 1:
                raise RuntimeError(f"le numéro {action!r} n'est pas un token unique : {tokens}")
            ids.append(tokens[0])
        return ids

    # -- requêtes élémentaires -------------------------------------------------

    def prefill(self, ids: list[int]) -> dict:
        out = self.client.request(
            "POST", "/generate",
            {"input_ids": ids, "sampling_params": {"max_new_tokens": 0}},
        )
        return out["meta_info"]

    def score_body(self, prompts, action_ids, *, as_text: bool) -> dict:
        batch = isinstance(prompts, list) and prompts and isinstance(prompts[0], list)
        body = {
            "text" if as_text else "input_ids": prompts,
            "sampling_params": {"max_new_tokens": 1, "temperature": 0},
            "return_logprob": True,
            "token_ids_logprob": [action_ids] * len(prompts) if batch else action_ids,
        }
        return body

    # -- un lot ------------------------------------------------------------------

    def branches(self, participant: Participant, lot_index: int, suffix_cache: dict):
        """Les M branches du lot n° `lot_index` : (texte complet, tokens complets)."""
        ends = ticks(LOCUTION * 20)
        out = []
        for k in range(self.m):
            end = ends[lot_index * self.m + k]
            suffix = f"[Zorro parle] {(LOCUTION * 20)[:end]}\n<act> 1 2 3\nRéponse : "
            if suffix not in suffix_cache:
                suffix_cache[suffix] = self.tokenize(suffix)
            ids = participant.trunk_ids + suffix_cache[suffix]
            out.append((participant.trunk_text + suffix, ids))
        return out

    def lot(self, people: list[Participant], lot_index: int, mode: str, action_ids, pool):
        suffix_cache: dict = {}
        prepared = [self.branches(p, lot_index, suffix_cache) for p in people]
        start = time.perf_counter()
        futures = []
        for branches in prepared:
            match mode:
                case "texte":
                    for text, _ in branches:
                        body = self.score_body(text, action_ids, as_text=True)
                        futures.append(pool.submit(self.client.request, "POST", "/generate", body))
                case "tokens":
                    for _, ids in branches:
                        body = self.score_body(ids, action_ids, as_text=False)
                        futures.append(pool.submit(self.client.request, "POST", "/generate", body))
                case "groupe":
                    body = self.score_body([ids for _, ids in branches], action_ids, as_text=False)
                    futures.append(pool.submit(self.client.request, "POST", "/generate", body))
        results = []
        for future in futures:
            out = future.result()
            results.extend(out if isinstance(out, list) else [out])
        elapsed = time.perf_counter() - start
        prompt = sum(r["meta_info"].get("prompt_tokens", 0) for r in results)
        cached = sum(r["meta_info"].get("cached_tokens", 0) for r in results)
        mass = [candidate_mass(r["meta_info"]) for r in results]
        return {
            "seconds": elapsed,
            "requests": len(results),
            "prompt_tokens": prompt,
            "cached_tokens": cached,
            "computed_tokens": prompt - cached,
            "action_mass": [m for m in mass if m is not None],
        }

    def generate(self, participant: Participant, max_new_tokens: int, lot_index: int) -> dict:
        """Génère la suite de la locution en cours, telle qu'elle est au début du lot
        `lot_index` : comme en jeu, la génération prolonge le contexte courant (et non le
        tronc nu, dont l'état peut avoir été évincé sans dommage)."""
        end = ticks(LOCUTION * 20)[lot_index * self.m]
        suffix = f"[Zorro parle] {(LOCUTION * 20)[:end]}\n<generate>\n"
        prompt = participant.trunk_ids + self.tokenize(suffix)
        body = {
            "input_ids": prompt,
            "sampling_params": {
                "max_new_tokens": max_new_tokens, "temperature": 0.8, "ignore_eos": True,
            },
            "stream": True,
        }
        start = time.perf_counter()
        first = None
        tokens = 0
        meta = {}
        for chunk in self.client.stream("/generate", body):
            meta = chunk.get("meta_info", meta)
            tokens = meta.get("completion_tokens", tokens)
            if first is None and tokens >= 1:
                first = time.perf_counter() - start
        total = time.perf_counter() - start
        decode = (tokens - 1) / (total - first) if first is not None and tokens > 1 else None
        return {
            "ttft": first, "seconds": total, "tokens": tokens,
            "decode_tok_s": decode, "cached_tokens": meta.get("cached_tokens"),
        }


def candidate_mass(meta: dict) -> float | None:
    """Probabilité totale des numéros d'action pour le premier token de réponse."""
    entries = meta.get("output_token_ids_logprobs")
    if not entries:
        return None
    first = entries[0]
    total = 0.0
    for item in first or []:
        logprob = item[0] if isinstance(item, (list, tuple)) else item
        if logprob is not None:
            total += math.exp(logprob)
    return total


def recomputed(runs: list[dict], size: int) -> str:
    """Lots qui ont recalculé au moins un demi-tronc : signe qu'un tronc a été évincé."""
    count = sum(1 for r in runs if r["computed_tokens"] > size // 2)
    return f"  troncs recalculés : {count}" if count else ""


def summary(values: list[float]) -> str:
    if not values:
        return "—"
    return f"méd {statistics.median(values) * 1000:7.1f} ms  max {max(values) * 1000:7.1f} ms"


def run_size(bench: Bench, size: int, reps: int, gen_tokens: int, modes, pool) -> dict:
    client = bench.client
    print(f"\n=== Tronc de {size} tokens, {bench.participants} participants, M = {bench.m} ===")
    client.request("POST", "/flush_cache")
    people = [bench.build_participant(i, size) for i in range(bench.participants)]
    action_ids = bench.action_ids()
    report: dict = {"size": size, "trunk_tokens": [len(p.trunk_ids) for p in people]}

    cold = []
    for person in people:
        start = time.perf_counter()
        meta = bench.prefill(person.trunk_ids)
        cold.append({"seconds": time.perf_counter() - start, "cached": meta.get("cached_tokens")})
    report["cold_prefill"] = cold
    for person, entry in zip(people, cold):
        print(f"  tronc froid {person.name:<8} {entry['seconds'] * 1000:8.1f} ms"
              f"  (déjà en cache : {entry['cached']})")

    bench.lot(people, 0, "groupe", action_ids, pool)  # échauffement, non mesuré
    lot_index = 1
    report["lots"] = {}
    for mode in modes:
        runs = []
        for _ in range(reps):
            runs.append(bench.lot(people, lot_index, mode, action_ids, pool))
            lot_index += 1
        report["lots"][mode] = runs
        computed = statistics.median(r["computed_tokens"] for r in runs)
        masses = [m for r in runs for m in r["action_mass"]]
        mass = f"  masse des numéros méd {statistics.median(masses):.2f}" if masses else ""
        print(f"  lot {mode:<7} {summary([r['seconds'] for r in runs])}"
              f"  tokens calculés méd {computed:.0f}{mass}{recomputed(runs, size)}")

    report["residency_after_lots"] = residency(bench, people, "après les lots", lot_index)
    lot_index += 1  # le lot vérifié est désormais en cache : ne pas le mesurer

    with ThreadPoolExecutor(max_workers=1) as gen_pool:
        gen_future = gen_pool.submit(bench.generate, people[0], max(gen_tokens, 200), lot_index)
        time.sleep(0.2)
        loaded = []
        for _ in range(reps):
            if gen_future.done():
                break
            loaded.append(bench.lot(people, lot_index, "groupe", action_ids, pool))
            lot_index += 1
        background = gen_future.result()
    report["lots_during_generation"] = loaded
    report["background_generation"] = background
    print(f"  lot groupe pendant une génération {summary([r['seconds'] for r in loaded])}"
          f"  (génération : {fmt_rate(background['decode_tok_s'])}){recomputed(loaded, size)}")

    # Reconstruction (III.6) : un nouveau contexte froid, des deux tiers de la taille,
    # est calculé pendant que les lots continuent.
    rebuilt = bench.build_participant(len(people), size * 2 // 3)
    with ThreadPoolExecutor(max_workers=1) as rebuild_pool:
        start = time.perf_counter()
        rebuild_future = rebuild_pool.submit(bench.prefill, rebuilt.trunk_ids)
        during = []
        while not rebuild_future.done():
            during.append(bench.lot(people, lot_index, "groupe", action_ids, pool))
            lot_index += 1
        rebuild_future.result()
        rebuild_seconds = time.perf_counter() - start
    report["lots_during_rebuild"] = during
    report["rebuild"] = {"tokens": len(rebuilt.trunk_ids), "seconds": rebuild_seconds}
    print(f"  lot groupe pendant une reconstruction {summary([r['seconds'] for r in during])}"
          f"  ({len(during)} lots ; contexte de {len(rebuilt.trunk_ids)} tokens calculé en"
          f" {rebuild_seconds:.1f} s){recomputed(during, size)}")

    gen = bench.generate(people[0], gen_tokens, lot_index)
    report["generation"] = gen
    print(f"  génération de {gen['tokens']} tokens : premier token "
          f"{(gen['ttft'] or 0) * 1000:.1f} ms, débit {fmt_rate(gen['decode_tok_s'])}")

    report["residency"] = residency(bench, people, "à la fin", lot_index)
    return report


def residency(bench: Bench, people: list[Participant], when: str, lot_index: int) -> list[dict]:
    """Ce qui est encore en cache pour chaque participant, interrogé dans l'ordre inverse
    des lots (le dernier participant d'abord) :

    - le contexte courant, c'est-à-dire le prompt de la première branche du lot suivant
      (tronc et locution en cours) : c'est ce dont la suite a besoin ;
    - le tronc nu : il peut être évincé sans dommage dès qu'un point de sauvegarde plus
      profond (dans la locution) le remplace.

    La vérification met elle-même des états en cache, ce qui peut évincer d'autres
    états quand la réserve est pleine."""
    entries = []
    for person in reversed(people):
        _, ids = bench.branches(person, lot_index, {})[0]
        current = bench.prefill(ids)
        bare = bench.prefill(person.trunk_ids)
        entries.append({
            "name": person.name,
            "current_cached": current.get("cached_tokens"), "current_tokens": len(ids),
            "trunk_cached": bare.get("cached_tokens"), "trunk_tokens": len(person.trunk_ids),
        })
    text = ", ".join(
        f"{e['name']} contexte {e['current_cached']} / {e['current_tokens']}"
        f" tronc nu {e['trunk_cached']} / {e['trunk_tokens']}"
        for e in entries
    )
    print(f"  en cache {when} : {text}")
    return entries


def fmt_rate(rate: float | None) -> str:
    return "—" if rate is None else f"{rate:.0f} tok/s"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://localhost:30000")
    parser.add_argument("--sizes", default="2000,10000,30000,50000",
                        help="tailles de tronc en tokens, séparées par des virgules")
    parser.add_argument("--participants", type=int, default=2)
    parser.add_argument("-m", type=int, default=5, help="ticks par lot")
    parser.add_argument("--reps", type=int, default=10, help="lots mesurés par mode")
    parser.add_argument("--gen-tokens", type=int, default=30)
    parser.add_argument("--modes", default="tokens,groupe",
                        help="parmi texte, tokens, groupe")
    parser.add_argument("--timeout", type=float, default=600)
    parser.add_argument("--out", default=str(Path(__file__).parent / "results"))
    args = parser.parse_args()

    client = Client(args.url, args.timeout)
    info = client.request("GET", "/model_info")
    print(f"Modèle : {info.get('model_path')}")
    bench = Bench(client, args.m, args.participants)
    modes = args.modes.split(",")
    sizes = [int(s) for s in args.sizes.split(",")]
    workers = args.participants * args.m + 4
    reports = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for size in sizes:
            reports.append(run_size(bench, size, args.reps, args.gen_tokens, modes, pool))

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{datetime.now():%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps({"args": vars(args), "model": info, "sizes": reports}, indent=2))
    print(f"\nRésultats détaillés : {path}")


if __name__ == "__main__":
    main()
