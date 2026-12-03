"""Télémétrie de la carte et du serveur d'inférence, sur l'hôte Windows
(`exps/limites_sglang/`, conception 9.7) : de quoi dater un dysfonctionnement
— un serveur qui s'effondre, la mémoire de la carte qui déborde dans la
mémoire partagée — et le confronter à l'état de la carte, sur une seule
horloge (celle de l'hôte). L'optimiseur la tient pendant toute une
optimisation ; `exps/limites_sglang/telemetrie.py` autour d'une autre
commande.

Écrit dans son dossier :

- `gpu.csv` : chaque seconde, l'état de performance, les fréquences, la
  consommation, la température, l'utilisation, la mémoire dédiée occupée et
  les raisons de bridage (nvidia-smi) ;
- `memoire.csv` : chaque seconde, la mémoire dédiée et la mémoire partagée
  utilisées sur chaque adaptateur, selon Windows (compteurs « GPU Adapter
  Memory ») — la mémoire partagée qui monte signe le débordement ;
- `docker.csv` : toutes les cinq secondes, la mémoire et le processeur du
  conteneur qui publie le port du serveur (`docker stats`) ;
- `serveur.log` : le journal de ce conteneur, horodaté (`docker logs -f
  -t`), sans les lignes d'accès HTTP ni celles de chaque précalcul — plus de
  95 % du journal (essai9 : 1,2 Go en une nuit, deux millions de lignes
  « POST /detokenize ») — ; quand le conteneur change — l'optimiseur passe
  d'un modèle à l'autre —, le journal du nouveau suit, après une ligne qui
  le dit ;
- `requetes.csv` : chaque minute, le nombre de ces lignes écartées, par
  sorte (une requête par point d'entrée, `prefill` pour un précalcul).

Une source indisponible est signalée et n'arrête pas les autres.
"""

import ctypes
import re
import subprocess
import threading
from collections import Counter
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

PORT = 30000
GPU_FIELDS = ("timestamp", "pstate", "clocks.sm", "clocks.mem", "power.draw",
              "temperature.gpu", "utilization.gpu", "utilization.memory", "memory.used",
              "memory.total")
#: Le nom du champ des raisons de bridage change selon la version du pilote.
REASON_FIELDS = ("clocks_event_reasons.active", "clocks_throttle_reasons.active")
MEMORY_COUNTERS = (r"\GPU Adapter Memory(*)\Dedicated Usage",
                   r"\GPU Adapter Memory(*)\Shared Usage")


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


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


#: Une ligne d'accès HTTP du serveur (« "POST /detokenize HTTP/1.1" 200 »),
#: et une ligne de précalcul : comptées, pas gardées.
_ACCESS = re.compile(r'"(?:GET|POST|PUT|DELETE) (/[\w/]*)')
_PREFILL = re.compile(r"\] Prefill batch")


def kind_of(line: str) -> str | None:
    """La sorte d'une ligne du journal du serveur à écarter (le point
    d'entrée d'une requête, `prefill`), None pour une ligne à garder."""
    found = _ACCESS.search(line)
    if found:
        return found.group(1)
    return "prefill" if _PREFILL.search(line) else None


class Telemetry:
    """La télémétrie, dans `folder`, tant qu'elle tourne (`start`, `stop`).
    `run` et `popen` lancent les commandes (`subprocess`), `note` dit ce qui
    ne va pas ; `gpu` et `memory` : les sources de la carte et de Windows."""

    def __init__(self, folder: Path, port: int = PORT,
                 run: Callable[..., Any] = subprocess.run,
                 popen: Callable[..., Any] = subprocess.Popen,
                 note: Callable[[str], None] = print,
                 gpu: bool = True, memory: bool = True, period: float = 5.0):
        self.folder = folder
        self.port = port
        self._run, self._popen, self._note = run, popen, note
        self._gpu, self._memory, self.period = gpu, memory, period
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._processes: list[Any] = []
        self._logs: Any = None
        self.container: str | None = None
        self._counts: Counter = Counter()
        self._counts_lock = threading.Lock()
        self._minute = now()[:16]

    def start(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        if self._gpu:
            self._processes.append(self._start_gpu())
        targets = [self._follow_docker, self._write_counts] + (
            [self._watch_memory] if self._memory else [])
        for target in targets:
            thread = threading.Thread(target=target, daemon=True)
            thread.start()
            self._threads.append(thread)

    def stop(self) -> None:
        self._stop.set()
        for thread in self._threads:
            thread.join(timeout=30)
        for process in [*self._processes, self._logs]:
            if process is not None:
                process.terminate()

    # --- la carte et Windows ---

    def _start_gpu(self) -> Any:
        try:
            fields = self._gpu_fields()
            out = (self.folder / "gpu.csv").open("w", encoding="utf-8")
            out.write(",".join(fields) + "\n")
            out.flush()
            return self._popen(["nvidia-smi", f"--query-gpu={','.join(fields)}",
                                "--format=csv,noheader,nounits", "-l", "1"],
                               stdout=out, stderr=subprocess.STDOUT)
        except OSError as error:
            self._note(f"nvidia-smi indisponible : {error!r}")
            return None

    def _gpu_fields(self) -> list[str]:
        """Les champs de nvidia-smi, avec celui des raisons de bridage s'il en
        connaît un."""
        for reason in REASON_FIELDS:
            probe = self._run(["nvidia-smi", f"--query-gpu={reason}", "--format=csv"],
                              capture_output=True, text=True)
            if probe.returncode == 0:
                return [*GPU_FIELDS, reason]
        return list(GPU_FIELDS)

    def _watch_memory(self) -> None:
        try:
            pdh = _Pdh(MEMORY_COUNTERS)
        except (OSError, AttributeError) as error:
            self._note(f"compteurs de mémoire de Windows indisponibles : {error!r}")
            return
        with (self.folder / "memoire.csv").open("w", encoding="utf-8") as out:
            out.write("instant,compteur,adaptateur,octets\n")
            while not self._stop.wait(1.0):
                try:
                    rows = pdh.read()
                except OSError as error:
                    self._note(f"compteurs de mémoire : {error!r}")
                    continue
                stamp = now()
                for name, instance, value in rows:
                    if value:  # les adaptateurs sans mémoire occupée n'apprennent rien
                        out.write(f"{stamp},{name},{instance},{value:.0f}\n")
                out.flush()

    # --- le conteneur du serveur ---

    def _docker(self, command: Sequence[str]) -> str | None:
        """La sortie d'une commande docker, None si elle échoue."""
        try:
            found = self._run(list(command), capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired) as error:
            self._note(f"{' '.join(command[:2])} : {error!r}")
            return None
        return found.stdout if found.returncode == 0 else None

    def _follow_docker(self) -> None:
        """Toutes les `period` secondes : le conteneur qui publie le port —
        s'il a changé, son journal suit le précédent dans `serveur.log` —, et
        sa mémoire et son processeur dans `docker.csv`."""
        with (self.folder / "docker.csv").open("a", encoding="utf-8") as out:
            out.write("instant,conteneur,memoire,memoire_pourcent,processeur_pourcent\n")
            while True:
                self.check(out)
                if self._stop.wait(self.period):
                    return

    def check(self, out: Any) -> None:
        """Un relevé du conteneur du port (voir `_follow_docker`)."""
        found = self._docker(["docker", "ps", "--filter", f"publish={self.port}",
                              "--format", "{{.ID}}"])
        current = (found or "").split()[0] if (found or "").split() else None
        if found is not None and current != self.container:
            self._switch(current)
        if self.container is None:
            return
        stats = self._docker(["docker", "stats", "--no-stream", "--format",
                              "{{.MemUsage}};{{.MemPerc}};{{.CPUPerc}}", self.container])
        if stats is None:
            return
        usage, percent, cpu = (stats.strip().split(";") + ["", "", ""])[:3]
        out.write(f"{now()},{self.container},{usage.split('/')[0].strip()},{percent},{cpu}\n")
        out.flush()

    def _switch(self, container: str | None) -> None:
        """Le journal du nouveau conteneur, à la suite de `serveur.log`."""
        if self._logs is not None:
            self._logs.terminate()
            self._logs = None
        self.container = container
        with (self.folder / "serveur.log").open("a", encoding="utf-8") as log:
            log.write(f"=== {now()} : "
                      + (f"conteneur {container}" if container else "plus de conteneur sur le "
                         f"port {self.port}") + " ===\n")
        if container is None:
            return
        try:
            self._logs = self._popen(["docker", "logs", "-f", "-t", container],
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     text=True, encoding="utf-8", errors="replace")
        except OSError as error:
            self._note(f"journal du serveur indisponible : {error!r}")
            return
        threading.Thread(target=self.filter_logs, args=(self._logs.stdout,),
                         daemon=True).start()

    def filter_logs(self, lines: Any) -> None:
        """Le journal d'un conteneur dans `serveur.log`, les lignes d'accès et
        de précalcul comptées au lieu d'être gardées (jusqu'à la fin du
        journal, quand le conteneur s'arrête ou que la télémétrie cesse de le
        suivre)."""
        with (self.folder / "serveur.log").open("a", encoding="utf-8") as log:
            for line in lines:
                kind = kind_of(line)
                if kind is None:
                    log.write(line)
                    log.flush()
                    continue
                with self._counts_lock:
                    self._counts[kind] += 1

    def _write_counts(self) -> None:
        """Chaque minute, les lignes écartées de la minute, par sorte, dans
        `requetes.csv`."""
        with (self.folder / "requetes.csv").open("a", encoding="utf-8") as out:
            out.write("minute,sorte,lignes\n")
            while True:
                stopping = self._stop.wait(60.0)
                self.flush_counts(out)
                if stopping:
                    return

    def flush_counts(self, out: Any) -> None:
        with self._counts_lock:
            counts, self._counts = self._counts, Counter()
            minute, self._minute = self._minute, now()[:16]
        for kind, count in sorted(counts.items()):
            out.write(f"{minute},{kind},{count}\n")
        out.flush()
