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

    def popen(self, command, **options):
        self.followed.append(command[-1])
        return SimpleNamespace(terminate=lambda: None, stdout=[])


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


def test_the_server_log_keeps_what_matters_and_counts_the_rest(tmp_path):
    """Les lignes d'accès HTTP et de précalcul — plus de 95 % du journal —
    sont comptées par minute au lieu d'être gardées."""
    telemetry = Telemetry(tmp_path, note=lambda t: None, gpu=False, memory=False)
    lines = [
        '2026-12-02T14:48:06Z INFO:     172.17.0.1:5 - "POST /detokenize HTTP/1.1" 200 OK\n',
        '2026-12-02T14:48:06Z INFO:     172.17.0.1:5 - "POST /detokenize HTTP/1.1" 200 OK\n',
        '2026-12-02T14:48:06Z INFO:     172.17.0.1:5 - "POST /generate HTTP/1.1" 200 OK\n',
        "2026-12-02T14:48:06Z [2026-12-02 14:48:06] Prefill batch, #new-seq: 1\n",
        "2026-12-02T14:48:07Z [2026-12-02 14:48:07] Decode batch, #running-req: 3\n",
        "2026-12-02T14:48:08Z WARNING: something odd\n",
    ]
    telemetry.filter_logs(lines)
    kept = (tmp_path / "serveur.log").read_text(encoding="utf-8")
    assert "Decode batch" in kept and "WARNING" in kept
    assert "detokenize" not in kept and "Prefill" not in kept
    with (tmp_path / "requetes.csv").open("w", encoding="utf-8") as out:
        telemetry.flush_counts(out)
    rows = sorted(r.split(",", 1)[1] for r in
                  (tmp_path / "requetes.csv").read_text(encoding="utf-8").splitlines())
    assert rows == ["/detokenize,2", "/generate,1", "prefill,1"]
