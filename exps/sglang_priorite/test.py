"""Vérifie le comportement de SGLang qu'attend la conception (7.2) :

1. la priorité choisit quelle requête en attente est admise (plus petite valeur
   d'abord) ;
2. elle ne préempte pas une requête en cours ;
3. `/abort_request` interrompt une requête en cours, désignée par son
   identifiant exact.

Le serveur doit être lancé avec `--enable-priority-scheduling
--disable-priority-preemption --schedule-low-priority-values-first` et, pour
ce test seulement, `--max-running-requests 2` (pour remplir le serveur avec
deux requêtes). Usage : `python exps/sglang_priorite/test.py`.
"""

import argparse
import http.client
import json
import threading
import time
from urllib.parse import urlparse

LONG = 400  # tokens d'une requête longue
SHORT = 20  # tokens d'une requête courte


class Client:
    def __init__(self, url: str) -> None:
        parsed = urlparse(url)
        self.host, self.port = parsed.hostname or "localhost", parsed.port or 80

    def request(self, method: str, path: str, body: dict | None = None):
        conn = http.client.HTTPConnection(self.host, self.port, timeout=600)
        try:
            data = None if body is None else json.dumps(body).encode()
            conn.request(method, path, body=data,
                         headers={"Content-Type": "application/json"} if data else {})
            response = conn.getresponse()
            payload = response.read()
            if response.status >= 400:
                raise RuntimeError(f"{method} {path} : HTTP {response.status} : {payload[:300]!r}")
            try:
                return json.loads(payload) if payload else None
            except json.JSONDecodeError:
                return payload.decode(errors="replace")
        finally:
            conn.close()


def generate(client: Client, ids: list[int], tokens: int, priority: int | None, rid: str):
    body = {
        "input_ids": ids,
        "sampling_params": {"max_new_tokens": tokens, "temperature": 0, "ignore_eos": True},
        "rid": rid,
    }
    if priority is not None:
        body["priority"] = priority
    return client.request("POST", "/generate", body)


def run_threads(jobs):
    """jobs : liste de (délai de départ, fonction) ; renvoie {nom: (fin, résultat)}."""
    start = time.perf_counter()
    results: dict = {}

    def worker(name, delay, fn):
        time.sleep(delay)
        try:
            out = fn()
        except Exception as exc:  # noqa: BLE001 - rapporté tel quel
            out = {"erreur": str(exc)}
        results[name] = (time.perf_counter() - start, out)

    threads = [threading.Thread(target=worker, args=job) for job in jobs]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


def finish(out) -> str:
    if isinstance(out, dict) and "meta_info" in out:
        reason = out["meta_info"].get("finish_reason") or {}
        tokens = out["meta_info"].get("completion_tokens")
        return f"{reason.get('type', reason)}, {tokens} tokens"
    return str(out)[:120]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://localhost:30000")
    args = parser.parse_args()
    client = Client(args.url)

    info = client.request("GET", "/server_info")
    keys = ["enable_priority_scheduling", "disable_priority_preemption",
            "schedule_low_priority_values_first", "max_running_requests"]
    args_found = info if isinstance(info, dict) else {}
    print("Réglages du serveur :", {k: args_found.get(k) for k in keys}, flush=True)

    ids = client.request("POST", "/tokenize",
                         {"prompt": "Raconte une longue histoire de dragon. " * 4,
                          "add_special_tokens": False})["tokens"]
    tag = f"jidar-test-{int(time.time())}"

    print("\n1. Référence : une requête longue seule")
    alone = run_threads([("seule", 0, lambda: generate(client, ids, LONG, 1000, f"{tag}-seule"))])
    t_alone = alone["seule"][0]
    print(f"   {t_alone:.2f} s ({finish(alone['seule'][1])})")

    print("\n2. Serveur rempli par deux longues (priorité 1000), puis quatre courtes")
    print("   arrivent (priorités 40, 10, 30, 20, dans cet ordre)")
    jobs = [
        (f"longue-{i}", 0, lambda i=i: generate(client, ids, LONG, 1000, f"{tag}-longue-{i}"))
        for i in range(2)
    ]
    for k, prio in enumerate([40, 10, 30, 20]):
        jobs.append((f"courte-p{prio}", 0.5 + 0.05 * k,
                     lambda prio=prio: generate(client, ids, SHORT, prio, f"{tag}-p{prio}")))
    results = run_threads(jobs)
    for name, (end, out) in sorted(results.items(), key=lambda kv: kv[1][0]):
        print(f"   fin à {end:6.2f} s : {name:<12} ({finish(out)})")
    longs = [results[f"longue-{i}"][0] for i in range(2)]
    shorts = {n: e for n, (e, _) in results.items() if n.startswith("courte")}
    preempted = min(shorts.values()) < min(longs)
    order = [n for n, _ in sorted(shorts.items(), key=lambda kv: kv[1])]
    print(f"   longues : {longs[0]:.2f} et {longs[1]:.2f} s, contre {t_alone:.2f} s seule")
    print(f"   préemption : {'OUI (une courte a fini avant les longues)' if preempted else 'non'}")
    print(f"   ordre de fin des courtes : {', '.join(order)} (attendu : p10, p20, p30, p40, "
          "par paires)")

    print("\n3. Annulation par identifiant exact (une requête annulée, l'autre non)")
    prefix = f"{tag}-annule"
    jobs = [(f"annulée-{i}", 0, lambda i=i: generate(client, ids, LONG, 1000, f"{prefix}-{i}"))
            for i in range(2)]
    jobs.append(("abort", 1.0,
                 lambda: client.request("POST", "/abort_request", {"rid": f"{prefix}-0"})))
    results = run_threads(jobs)
    for name, (end, out) in sorted(results.items(), key=lambda kv: kv[1][0]):
        print(f"   fin à {end:6.2f} s : {name:<12} ({finish(out)})")
    print("   (attendu : annulée-0 revient vers 1 s en abort, annulée-1 va au bout ; le")
    print("   code de SGLang ignore un identifiant qui n'est pas exact quand il n'a qu'un")
    print("   fil de tokenisation, d'où l'annulation requête par requête)")


if __name__ == "__main__":
    main()
