"""Télémétrie de la carte et du serveur pendant une épreuve, sur l'hôte
Windows : tout ce qu'il faut pour dater un effondrement du serveur et le
confronter à l'état de la carte, sur une seule horloge (celle de l'hôte).

Hypothèse principale (30 novembre 2026) : sous Windows, quand la mémoire de
la carte déborde, le pilote place le surplus dans la mémoire partagée (la
mémoire vive) sans aucune erreur, et tout ralentit d'un facteur cent — la
signature des effondrements observés. La mémoire partagée a déjà été vue
occupée avec Qwen à `--mem-fraction-static` 0,88 (`doc/serveurs.md`).

Usage, depuis la racine du dépôt, serveur lancé :

    python exps/limites_sglang/telemetrie.py -- python exps/limites_sglang/limites.py \
        --duree 3000 --cap 20000
    python exps/limites_sglang/telemetrie.py -- uv run python \
        exps/optimisation/optimiser.py --dossier …
    python exps/limites_sglang/telemetrie.py         (jusqu'à Ctrl-C)

(une seule ligne pour PowerShell ; les « \\ » ne sont là que pour la
largeur de ce texte)

Écrit dans `resultats/telemetrie-<horodatage>/` (non commité) :

- `gpu.csv` : chaque seconde, l'état de performance, les fréquences, la
  consommation, la température, l'utilisation, la mémoire dédiée occupée et
  les raisons de bridage (nvidia-smi) ;
- `memoire.csv` : chaque seconde, la mémoire dédiée et la mémoire partagée
  utilisées sur chaque adaptateur, selon Windows (compteurs « GPU Adapter
  Memory ») — la mémoire partagée qui monte signe le débordement ;
- `docker.csv` : toutes les cinq secondes, la mémoire et le processeur du
  conteneur du serveur (`docker stats`) ;
- `serveur.log` : le journal du conteneur du serveur, horodaté (`docker
  logs -f -t`), depuis son démarrage — un fichier neuf à chaque épreuve ;
- `commande.log` : la sortie de la commande lancée, s'il y en a une.

Une source indisponible est signalée et n'arrête pas les autres. La commande
lancée garde sa sortie à l'écran ; son code de sortie est rendu.
"""

import argparse
import ctypes
import os
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "resultats"
PORT = 30000
GPU_FIELDS = ("timestamp", "pstate", "clocks.sm", "clocks.mem", "power.draw",
              "temperature.gpu", "utilization.gpu", "utilization.memory", "memory.used",
              "memory.total")
#: Le nom du champ des raisons de bridage change selon la version du pilote.
REASON_FIELDS = ("clocks_event_reasons.active", "clocks_throttle_reasons.active")
MEMORY_COUNTERS = (r"\GPU Adapter Memory(*)\Dedicated Usage",
                   r"\GPU Adapter Memory(*)\Shared Usage")


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


def note(text: str) -> None:
    print(f"[télémétrie {now()[11:19]}] {text}", flush=True)


def gpu_fields() -> list[str]:
    """Les champs de nvidia-smi, avec celui des raisons de bridage s'il en
    connaît un."""
    for reason in REASON_FIELDS:
        probe = subprocess.run(["nvidia-smi", f"--query-gpu={reason}", "--format=csv"],
                               capture_output=True, text=True)
        if probe.returncode == 0:
            return [*GPU_FIELDS, reason]
    return list(GPU_FIELDS)


def start_gpu(folder: Path) -> subprocess.Popen | None:
    try:
        fields = gpu_fields()
        out = (folder / "gpu.csv").open("w", encoding="utf-8")
        out.write(",".join(fields) + "\n")
        out.flush()
        return subprocess.Popen(["nvidia-smi", f"--query-gpu={','.join(fields)}",
                                 "--format=csv,noheader,nounits", "-l", "1"],
                                stdout=out, stderr=subprocess.STDOUT)
    except OSError as error:
        note(f"nvidia-smi indisponible : {error!r}")
        return None


class _Value(ctypes.Structure):
    """PDH_FMT_COUNTERVALUE, lu en double."""

    _fields_ = [("status", ctypes.c_uint32), ("value", ctypes.c_double)]


class _Item(ctypes.Structure):
    """PDH_FMT_COUNTERVALUE_ITEM_W : une instance et sa valeur."""

    _fields_ = [("name", ctypes.c_wchar_p), ("value", _Value)]


class _Pdh:
    """Les compteurs de performance de Windows, par leurs noms anglais
    (`PdhAddEnglishCounterW` : indépendants de la langue du système), une
    instance par adaptateur (`*`)."""

    FMT_DOUBLE = 0x200
    MORE_DATA = 0x800007D2

    def __init__(self, paths: tuple[str, ...]):
        self.pdh = ctypes.WinDLL("pdh")
        self.query = ctypes.c_void_p()
        self._check(self.pdh.PdhOpenQueryW(None, None, ctypes.byref(self.query)), "ouverture")
        self.counters = []
        for path in paths:
            handle = ctypes.c_void_p()
            self._check(self.pdh.PdhAddEnglishCounterW(self.query, path, None,
                                                       ctypes.byref(handle)), path)
            self.counters.append((path.rsplit("\\", 1)[1], handle))
        self._check(self.pdh.PdhCollectQueryData(self.query), "première lecture")

    @staticmethod
    def _check(status: int, what: str) -> None:
        if status != 0:
            raise OSError(f"PDH {what} : code {status & 0xFFFFFFFF:#x}")

    def read(self) -> list[tuple[str, str, float]]:
        """(compteur, instance, valeur) de chaque instance, à cet instant."""
        self._check(self.pdh.PdhCollectQueryData(self.query), "lecture")
        rows = []
        for name, handle in self.counters:
            size, count = ctypes.c_uint32(0), ctypes.c_uint32(0)
            status = self.pdh.PdhGetFormattedCounterArrayW(
                handle, self.FMT_DOUBLE, ctypes.byref(size), ctypes.byref(count), None)
            if status & 0xFFFFFFFF != self.MORE_DATA:
                self._check(status, f"taille de {name}")
            buffer = ctypes.create_string_buffer(size.value)
            self._check(self.pdh.PdhGetFormattedCounterArrayW(
                handle, self.FMT_DOUBLE, ctypes.byref(size), ctypes.byref(count), buffer),
                name)
            items = ctypes.cast(buffer, ctypes.POINTER(_Item))
            for index in range(count.value):
                rows.append((name, items[index].name, items[index].value.value))
        return rows


def watch_memory(folder: Path, stop: threading.Event) -> None:
    try:
        pdh = _Pdh(MEMORY_COUNTERS)
    except (OSError, AttributeError) as error:
        note(f"compteurs de mémoire de Windows indisponibles : {error!r}")
        return
    with (folder / "memoire.csv").open("w", encoding="utf-8") as out:
        out.write("instant,compteur,adaptateur,octets\n")
        while not stop.wait(1.0):
            try:
                rows = pdh.read()
            except OSError as error:
                note(f"compteurs de mémoire : {error!r}")
                continue
            stamp = now()
            for name, instance, value in rows:
                if value:  # les adaptateurs sans mémoire occupée n'apprennent rien
                    out.write(f"{stamp},{name},{instance},{value:.0f}\n")
            out.flush()


def container() -> str | None:
    """Le conteneur qui publie le port du serveur."""
    try:
        found = subprocess.run(["docker", "ps", "--filter", f"publish={PORT}", "--format",
                                "{{.ID}}"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as error:
        note(f"docker indisponible : {error!r}")
        return None
    ids = found.stdout.split()
    if not ids:
        note(f"aucun conteneur ne publie le port {PORT} : pas de journal du serveur")
    return ids[0] if ids else None


def start_logs(folder: Path, cid: str) -> subprocess.Popen | None:
    try:
        out = (folder / "serveur.log").open("w", encoding="utf-8")
        return subprocess.Popen(["docker", "logs", "-f", "-t", cid], stdout=out,
                                stderr=subprocess.STDOUT)
    except OSError as error:
        note(f"journal du serveur indisponible : {error!r}")
        return None


def watch_docker(folder: Path, cid: str, stop: threading.Event) -> None:
    with (folder / "docker.csv").open("w", encoding="utf-8") as out:
        out.write("instant,memoire,memoire_pourcent,processeur_pourcent\n")
        while not stop.wait(5.0):
            try:
                found = subprocess.run(
                    ["docker", "stats", "--no-stream", "--format",
                     "{{.MemUsage}};{{.MemPerc}};{{.CPUPerc}}", cid],
                    capture_output=True, text=True, timeout=30)
            except (OSError, subprocess.TimeoutExpired) as error:
                note(f"docker stats : {error!r}")
                continue
            if found.returncode != 0:
                note("docker stats : le conteneur ne répond plus (arrêté ?)")
                return
            usage, percent, cpu = (found.stdout.strip().split(";") + ["", "", ""])[:3]
            out.write(f"{now()},{usage.split('/')[0].strip()},{percent},{cpu}\n")
            out.flush()


def run_command(command: list[str], folder: Path) -> int:
    """Lance la commande, sa sortie à l'écran et dans `commande.log`, chaque
    ligne horodatée dans le fichier."""
    with (folder / "commande.log").open("w", encoding="utf-8") as log:
        log.write(f"{now()} $ {subprocess.list2cmdline(command)}\n")
        # une commande Python écrit sa sortie au fil de l'eau et en UTF-8 dans le tube
        env = os.environ | {"PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   text=True, encoding="utf-8", errors="replace", bufsize=1,
                                   env=env)
        try:
            for line in process.stdout:
                sys.stdout.write(line)
                log.write(f"{now()} {line}")
                log.flush()
        except KeyboardInterrupt:
            process.wait()
        return process.wait()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("commande", nargs=argparse.REMAINDER,
                        help="après « -- » : la commande à lancer pendant la télémétrie")
    args = parser.parse_args()
    command = args.commande[1:] if args.commande[:1] == ["--"] else args.commande

    folder = RESULTS / f"telemetrie-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    folder.mkdir(parents=True, exist_ok=True)
    note(f"dossier : {folder}")
    stop = threading.Event()
    processes = [start_gpu(folder)]
    threads = [threading.Thread(target=watch_memory, args=(folder, stop), daemon=True)]
    cid = container()
    if cid:
        processes.append(start_logs(folder, cid))
        threads.append(threading.Thread(target=watch_docker, args=(folder, cid, stop),
                                        daemon=True))
    for thread in threads:
        thread.start()
    code = 0
    try:
        if command:
            code = run_command(command, folder)
            note(f"commande finie (code {code})")
        else:
            note("Ctrl-C pour arrêter")
            while True:
                time.sleep(1)
    except KeyboardInterrupt:
        note("arrêt")
    finally:
        stop.set()
        for process in processes:
            if process is not None:
                process.terminate()
        for thread in threads:
            thread.join(timeout=10)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
