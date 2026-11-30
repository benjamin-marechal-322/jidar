"""Met bout à bout, sur l'horloge de l'hôte, ce qu'a recueilli
`telemetrie.py` : une ligne par fenêtre de temps, avec la latence vue par
l'épreuve, le débit et la file du serveur, et l'état de la carte — pour
voir ce qui change au moment d'un effondrement.

Usage : python exps/limites_sglang/analyse_telemetrie.py DOSSIER [--pas 30]

Colonnes : l'heure (début de la fenêtre) ; `lat` la latence médiane et la
pire de l'épreuve (ms, ses lignes « t = … ») ; `décode` le débit de
génération médian du serveur (tokens/s) et `file` la file d'attente
maximale ; `cache` l'occupation du cache de préfixes (%) ; `dédiée` et
`partagée` la mémoire de la carte selon Windows (Mio) ; `nv` la mémoire
occupée selon nvidia-smi (Mio) ; `P`, `MHz`, `W`, `°C` l'état de
performance, la fréquence des cœurs, la consommation et la température ;
`raisons` les raisons de bridage ; `conteneur` la mémoire du conteneur.
"""

import argparse
import csv
import re
import statistics
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

#: L'horloge du conteneur (journal de Docker) est en UTC ; celle de l'hôte, à
#: Paris, en hiver.
CONTAINER_OFFSET = timedelta(hours=1)
DECODE = re.compile(r"full token usage: ([\d.]+).*gen throughput \(token/s\): ([\d.]+), "
                    r"#queue-req: (\d+)")
LATENCY = re.compile(r"médiane (\d+), pire (\d+) ms")


def bucket(moment: datetime, step: int) -> datetime:
    """Le début de la fenêtre de `step` secondes où tombe l'instant."""
    since = moment - moment.replace(hour=0, minute=0, second=0, microsecond=0)
    return moment.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(
        seconds=int(since.total_seconds()) // step * step)


def read(folder: Path, step: int) -> dict[datetime, dict[str, list]]:
    rows: dict[datetime, dict[str, list]] = defaultdict(lambda: defaultdict(list))

    def put(moment: datetime, key: str, value) -> None:
        rows[bucket(moment, step)][key].append(value)

    gpu = folder / "gpu.csv"
    if gpu.exists():
        with gpu.open(encoding="utf-8") as source:
            reader = csv.reader(source)
            header = [h.strip() for h in next(reader)]
            for line in reader:
                if len(line) != len(header):
                    continue
                item = dict(zip(header, (v.strip() for v in line)))
                try:
                    moment = datetime.strptime(item["timestamp"], "%Y/%m/%d %H:%M:%S.%f")
                    put(moment, "nv", float(item["memory.used"]))
                    put(moment, "MHz", float(item["clocks.sm"]))
                    put(moment, "W", float(item["power.draw"]))
                    put(moment, "°C", float(item["temperature.gpu"]))
                except (KeyError, ValueError):
                    continue
                put(moment, "P", item["pstate"])
                put(moment, "raisons", item.get(header[-1], ""))
    memory = folder / "memoire.csv"
    if memory.exists():
        with memory.open(encoding="utf-8") as source:
            lines = list(csv.DictReader(source))
        dedicated = defaultdict(float)
        for item in lines:
            if item["compteur"] == "Dedicated Usage":
                dedicated[item["adaptateur"]] = max(dedicated[item["adaptateur"]],
                                                    float(item["octets"]))
        card = max(dedicated, key=dedicated.get) if dedicated else None
        for item in lines:
            if item["adaptateur"] != card:
                continue
            moment = datetime.strptime(item["instant"], "%Y-%m-%d %H:%M:%S.%f")
            key = "dédiée" if item["compteur"] == "Dedicated Usage" else "partagée"
            put(moment, key, float(item["octets"]) / 2**20)
    docker = folder / "docker.csv"
    if docker.exists():
        with docker.open(encoding="utf-8") as source:
            for item in csv.DictReader(source):
                moment = datetime.strptime(item["instant"], "%Y-%m-%d %H:%M:%S.%f")
                put(moment, "conteneur", item["memoire"])
    log = folder / "serveur.log"
    if log.exists():
        with log.open(encoding="utf-8", errors="replace") as source:
            for line in source:
                found = DECODE.search(line)
                if not found:
                    continue
                moment = datetime.fromisoformat(line[:26]) + CONTAINER_OFFSET
                put(moment, "cache", float(found[1]) * 100)
                put(moment, "décode", float(found[2]))
                put(moment, "file", int(found[3]))
    command = folder / "commande.log"
    if command.exists():
        with command.open(encoding="utf-8", errors="replace") as source:
            for line in source:
                found = LATENCY.search(line)
                if found:
                    moment = datetime.strptime(line[:23], "%Y-%m-%d %H:%M:%S.%f")
                    put(moment, "lat", (int(found[1]), int(found[2])))
    return rows


def cell(values: list, key: str) -> str:
    if not values:
        return "–"
    match key:
        case "lat":
            return f"{max(v[0] for v in values)}/{max(v[1] for v in values)}"
        case "file":
            return str(max(values))
        case "P" | "raisons" | "conteneur":
            return values[-1]
        case "décode" | "cache":
            return f"{statistics.median(values):.0f}"
        case _:
            return f"{max(values):.0f}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("dossier")
    parser.add_argument("--pas", type=int, default=30, help="secondes par ligne")
    args = parser.parse_args()
    rows = read(Path(args.dossier), args.pas)
    keys = ["lat", "décode", "file", "cache", "dédiée", "partagée", "nv", "P", "MHz", "W",
            "°C", "raisons", "conteneur"]
    print("heure     " + "".join(f"{k:>11}" for k in keys))
    # le journal du serveur remonte à son démarrage : on part de la télémétrie
    start = min((m for m, row in rows.items() if row.get("nv")), default=None)
    for moment in sorted(m for m in rows if start is None or m >= start):
        print(moment.strftime("%H:%M:%S  ")
              + "".join(f"{cell(rows[moment][k], k):>11}" for k in keys))


if __name__ == "__main__":
    main()
