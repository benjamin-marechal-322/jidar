"""Mesure la latence d'une petite requête au serveur (`/detokenize`) selon la
façon de se connecter, et les ports que chaque façon laisse réservés
(TIME_WAIT, sous Windows).

Usage (serveur lancé) : python exps/limites_sglang/connexions.py [--url …]

Modes, 200 requêtes chacun : une connexion neuve par requête, fermée en
douceur ; neuve, fermée par une réinitialisation (`SO_LINGER` à zéro, ce que
fait `SGLangService`) ; une connexion gardée. Vers `localhost`, puis vers
`127.0.0.1` si l'URL dit « localhost ».

Résultats du 30 novembre 2026 (Windows, Docker Desktop, `localhost`) : neuve
1,4 ms (sans compter l'ouverture de la connexion, comptée depuis) ; gardée
44 ms, TCP_NODELAY ou non (Python le règle de lui-même) — le relais de ports
de Docker ; `127.0.0.1` : toutes les connexions coupées
(`localhost` passe par ::1).
"""

import argparse
import http.client
import json
import socket
import statistics
import struct
import subprocess
import sys
import time
from urllib.parse import urlparse

BODY = json.dumps({"tokens": list(range(1000, 1200)), "skip_special_tokens": False}).encode()
HEADERS = {"Content-Type": "application/json"}
#: comme `jidar.inference.sglang` (le script tourne sans le paquet)
LINGER_RESET = struct.pack("HH", 1, 0) if sys.platform == "win32" else struct.pack("ii", 1, 0)


def reset_on_close(sock: socket.socket) -> None:
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, LINGER_RESET)


def once(conn: http.client.HTTPConnection, started: float) -> float:
    """La durée d'une requête depuis `started` (ouverture de la connexion
    comprise pour une connexion neuve)."""
    conn.request("POST", "/detokenize", body=BODY, headers=HEADERS)
    conn.getresponse().read()
    return time.perf_counter() - started


def measure(host: str, port: int, mode: str, count: int = 200) -> tuple[list[float], list]:
    """Les durées des requêtes réussies, et les erreurs (numéro, erreur) ;
    après une erreur, la connexion est refaite."""
    times, errors = [], []
    conn = None
    for index in range(count):
        started = time.perf_counter()
        try:
            if conn is None or mode.startswith("neuve"):
                if conn is not None:
                    conn.close()
                conn = http.client.HTTPConnection(host, port, timeout=30)
                conn.connect()
                if mode == "neuve+rst":
                    reset_on_close(conn.sock)
            times.append(once(conn, started))
        except (OSError, http.client.HTTPException) as error:
            errors.append((index, error))
            if conn is not None:
                conn.close()
            conn = None
    if conn is not None:
        conn.close()
    return times, errors


def time_waits(port: int) -> int | None:
    """Les connexions vers `port` en TIME_WAIT, selon netstat ; None sans
    netstat."""
    try:
        out = subprocess.run(["netstat", "-an"], capture_output=True, text=True,
                             errors="replace", timeout=60).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    return sum(1 for line in out.splitlines()
               if f":{port} " in line and "TIME_WAIT" in line)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://localhost:30000")
    args = parser.parse_args()
    parsed = urlparse(args.url)
    hosts = [parsed.hostname]
    if parsed.hostname == "localhost":
        hosts.append("127.0.0.1")
    probe = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=30)
    try:
        probe.request("GET", "/server_info")
        info = json.loads(probe.getresponse().read())
    except (OSError, http.client.HTTPException, ValueError) as error:
        # le relais de ports de Docker accepte la connexion même sans serveur
        # derrière, puis la coupe
        raise SystemExit(f"le serveur ne répond pas ({error!r}) : est-il lancé et prêt ?")
    print(f"serveur : {info.get('model_path', '?')}")
    nodelay = probe.sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY)
    probe.close()
    print(f"Python règle TCP_NODELAY de lui-même : {'oui' if nodelay else 'non'}")
    for host in hosts:
        for mode in ("neuve", "neuve+rst", "gardée"):
            before = time_waits(parsed.port)
            times, errors = measure(host, parsed.port, mode)
            after = time_waits(parsed.port)
            line = f"{host:10s} {mode:10s} "
            if before is not None and after is not None:
                line += f"TIME_WAIT {after - before:+4d}  "
            if times:
                line += (f"médiane {statistics.median(times) * 1000:6.1f} ms, "
                         f"pire {max(times) * 1000:6.1f} ms")
            if errors:
                index, error = errors[0]
                line += f" — {len(errors)} erreurs, la première à la requête {index} : {error!r}"
            print(line)


if __name__ == "__main__":
    main()
