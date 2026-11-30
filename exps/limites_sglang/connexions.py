"""Mesure la latence d'une petite requête au serveur (`/detokenize`) selon la
façon de se connecter, pour comprendre les 44 ms par requête observées sur
une connexion gardée le 30 novembre 2026 (essai5) — contre quelques
millisecondes avec une connexion neuve par requête.

Usage (serveur lancé) : python exps/limites_sglang/connexions.py [--url …]

Modes, 200 requêtes chacun : une connexion neuve par requête ; une connexion
gardée telle que Python la règle ; gardée avec TCP_NODELAY réglé à la main ;
les mêmes vers 127.0.0.1 si l'URL dit « localhost ». Affiche aussi si Python
règle TCP_NODELAY de lui-même.
"""

import argparse
import http.client
import json
import socket
import statistics
import time
from urllib.parse import urlparse

BODY = json.dumps({"tokens": list(range(1000, 1200)), "skip_special_tokens": False}).encode()
HEADERS = {"Content-Type": "application/json"}


def once(conn: http.client.HTTPConnection) -> float:
    started = time.perf_counter()
    conn.request("POST", "/detokenize", body=BODY, headers=HEADERS)
    conn.getresponse().read()
    return time.perf_counter() - started


def measure(host: str, port: int, mode: str, count: int = 200) -> list[float]:
    times = []
    conn = None
    for _ in range(count):
        if conn is None or mode == "neuve":
            if conn is not None:
                conn.close()
            conn = http.client.HTTPConnection(host, port, timeout=30)
            conn.connect()
            if mode == "gardée+nodelay":
                conn.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        times.append(once(conn))
    conn.close()
    return times


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://localhost:30000")
    args = parser.parse_args()
    parsed = urlparse(args.url)
    hosts = [parsed.hostname]
    if parsed.hostname == "localhost":
        hosts.append("127.0.0.1")
    probe = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=30)
    probe.connect()
    nodelay = probe.sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY)
    probe.close()
    print(f"Python règle TCP_NODELAY de lui-même : {'oui' if nodelay else 'non'}")
    for host in hosts:
        for mode in ("neuve", "gardée", "gardée+nodelay"):
            times = measure(host, parsed.port, mode)
            print(f"{host:10s} {mode:15s} médiane {statistics.median(times) * 1000:6.1f} ms, "
                  f"pire {max(times) * 1000:6.1f} ms")


if __name__ == "__main__":
    main()
