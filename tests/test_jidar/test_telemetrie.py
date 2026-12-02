"""La télémétrie de la carte et du serveur (conception 9.7) : le conteneur
du port suivi quand l'optimiseur passe d'un modèle à l'autre."""

from types import SimpleNamespace

from jidar.telemetrie import Telemetry


class Docker:
    """Docker en double : le conteneur qui publie le port, au fil des relevés."""

    def __init__(self, containers):
        self.containers = list(containers)
        self.current = None
        self.followed = []

    def run(self, command, **options):
        match command[:2]:
            case ["docker", "ps"]:
                self.current = self.containers.pop(0) if self.containers else self.current
                return SimpleNamespace(returncode=0, stdout=f"{self.current or ''}\n")
            case ["docker", "stats"]:
                return SimpleNamespace(returncode=0, stdout="20GiB / 32GiB;62.5%;104%\n")
        return SimpleNamespace(returncode=1, stdout="")

    def popen(self, command, stdout=None, stderr=None):
        self.followed.append(command[-1])
        return SimpleNamespace(terminate=lambda: None)


def test_the_server_container_is_followed_when_it_changes(tmp_path):
    docker = Docker(["gemma1", "gemma1", None, "qwen22", "qwen22"])
    telemetry = Telemetry(tmp_path, run=docker.run, popen=docker.popen, note=lambda t: None,
                          gpu=False, memory=False)
    with (tmp_path / "docker.csv").open("w", encoding="utf-8") as out:
        for _ in range(5):
            telemetry.check(out)
    assert docker.followed == ["gemma1", "qwen22"]  # un journal par conteneur, à la suite
    log = (tmp_path / "serveur.log").read_text(encoding="utf-8")
    assert log.count("=== ") == 3 and "plus de conteneur sur le port 30000" in log
    rows = (tmp_path / "docker.csv").read_text(encoding="utf-8").splitlines()
    assert [row.split(",")[1] for row in rows] == ["gemma1", "gemma1", "qwen22", "qwen22"]
    assert rows[0].split(",")[2:] == ["20GiB", "62.5%", "104%"]


def test_a_started_telemetry_stops_cleanly_without_its_windows_sources(tmp_path):
    docker = Docker(["gemma1"])
    telemetry = Telemetry(tmp_path / "t", run=docker.run, popen=docker.popen,
                          note=lambda t: None, gpu=False, memory=False, period=0.01)
    telemetry.start()
    telemetry.stop()
    assert (tmp_path / "t" / "docker.csv").read_text(encoding="utf-8").startswith(
        "instant,conteneur,memoire")
