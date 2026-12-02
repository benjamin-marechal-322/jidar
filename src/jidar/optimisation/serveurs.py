"""Les serveurs d'inférence que l'optimisation lance elle-même (conception
9.7) : un modèle joue et écrit les candidats, un autre juge, et un seul tient
sur la carte. Avant chaque étape qui interroge un modèle, l'optimisation
s'assure qu'il est servi (`Servers.ensure`) : sinon, elle arrête le serveur
qui écoute sur le port, lance celui du modèle (Docker, commandes de
`exps/optimisation/serveurs.toml`, reprises de `doc/serveurs.md`), attend
qu'il réponde, et rend un service neuf — un service garde des tokens et le
gabarit de chat de son modèle, qu'un autre modèle ne partage pas."""

import subprocess
import time
import tomllib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jidar.inference import InferenceService, ServerUnreachable, SGLangError

#: Le nom du conteneur que l'optimisation lance.
CONTAINER = "jidar-sglang"


@dataclass(frozen=True)
class ServerSpec:
    """Comment lancer le serveur d'un modèle : le nom qu'il annonce
    (`model_path`, celui de sa fiche), l'image Docker, les options de
    `docker run` et la commande du conteneur."""

    model: str
    image: str
    docker: tuple[str, ...]
    command: tuple[str, ...]


def load_servers(path: Path) -> dict[str, ServerSpec]:
    """Les serveurs d'un fichier TOML (une section par serveur : `modele`,
    `image`, `docker`, `commande`), par modèle."""
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    out = {}
    for name, item in raw.get("serveurs", {}).items():
        try:
            spec = ServerSpec(item["modele"], item["image"], tuple(item["docker"]),
                              tuple(item["commande"]))
        except (KeyError, TypeError) as error:
            raise ValueError(f"{path} : serveur {name} incomplet ({error!r})") from None
        out[spec.model] = spec
    return out


def _run(command: Sequence[str]) -> subprocess.CompletedProcess:
    """Une commande Docker ; `RuntimeError` si elle ne rend pas la main en
    cinq minutes (Docker Desktop bloqué)."""
    try:
        return subprocess.run(list(command), capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=300)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{' '.join(command[:3])} ne rend pas la main") from None


class Servers:
    """Le pilote des serveurs. `make_service()` rend un service neuf, branché
    sur le port des serveurs ; `run` exécute une commande (`docker …`) et rend
    son résultat (code, sortie)."""

    def __init__(
        self,
        specs: dict[str, ServerSpec],
        make_service: Callable[[], InferenceService],
        port: int = 30000,
        run: Callable[[Sequence[str]], Any] = _run,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        log: Callable[[str], None] = print,
        timeout: float = 1800.0,
    ):
        self.specs = specs
        self.make_service = make_service
        self.port = port
        self._run = run
        self._sleep = sleep
        self._clock = clock
        #: où dire ce que fait le pilote (le journal de l'optimisation)
        self.log = log
        self.timeout = timeout
        self.service = make_service()

    def served(self) -> str | None:
        """Le modèle que sert le serveur du port, None si rien n'y répond."""
        try:
            return self.service.server_info().get("model_path")
        except (ServerUnreachable, SGLangError, OSError):  # arrêté, en train de démarrer…
            return None

    def ensure(self, model: str) -> InferenceService:
        """Le service du modèle `model`, son serveur lancé au besoin (celui qui
        écoute sur le port arrêté avant)."""
        if self.served() == model:
            return self.service
        spec = self.specs.get(model)
        if spec is None:
            raise ValueError(f"pas de serveur décrit pour {model} (connus : {list(self.specs)})")
        started = self._clock()
        self.stop()
        self.log(f"serveurs : lancement de {model}")
        self._run(["docker", "rm", "-f", CONTAINER])
        result = self._run(["docker", "run", "-d", "--name", CONTAINER, *spec.docker,
                            spec.image, *spec.command])
        if result.returncode != 0:
            raise RuntimeError(f"docker run a échoué : {result.stderr.strip()}")
        self.service = self.make_service()
        while self.served() != model:
            alive = self._run(["docker", "ps", "-q", "--filter", f"name={CONTAINER}"])
            if not alive.stdout.strip():
                logs = self._run(["docker", "logs", "--tail", "40", CONTAINER])
                raise RuntimeError(f"le serveur de {model} s'est arrêté :\n"
                                   f"{logs.stdout}{logs.stderr}")
            if self._clock() - started > self.timeout:
                raise RuntimeError(f"le serveur de {model} ne répond pas après "
                                   f"{self.timeout:.0f} s")
            self._sleep(5.0)
        self.log(f"serveurs : {model} prêt en {self._clock() - started:.0f} s")
        return self.service

    def stop(self) -> None:
        """Arrête les conteneurs qui publient le port, et attend qu'il se
        taise."""
        found = self._run(["docker", "ps", "-q", "--filter", f"publish={self.port}"])
        ids = found.stdout.split()
        if ids:
            self.log(f"serveurs : arrêt de {self.served() or 'du serveur du port'}")
            self._run(["docker", "stop", *ids])
        self._run(["docker", "rm", "-f", CONTAINER])
        deadline = self._clock() + 120.0
        while self.served() is not None and self._clock() < deadline:
            self._sleep(2.0)
