"""Les serveurs que l'optimisation lance elle-même (conception 9.7) : un
modèle joue, un autre juge, un seul tient sur la carte."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from jidar.optimisation.serveurs import CONTAINER, Servers, ServerSpec, load_servers
from jidar.participants.llm import DATA_DIR, ModelSheet

SERVERS = Path(__file__).parents[3] / "exps" / "optimisation" / "serveurs.toml"


class Machine:
    """Docker et le port 30000, en double : un conteneur lancé sert son modèle
    après `boot` interrogations ; `crash` : il s'arrête au lieu de démarrer."""

    def __init__(self, serving=None, boot=2, crash=False):
        self.serving, self.boot, self.crash = serving, boot, crash
        self.starting = None
        self.commands = []

    def run(self, command):
        self.commands.append(list(command))
        out = ""
        match command[:2]:
            case ["docker", "ps"]:
                if "publish=30000" in command[-1]:
                    out = "abc123\n" if self.serving or self.starting else ""
                else:
                    out = "" if self.crash else "abc123\n"
            case ["docker", "stop"]:
                self.serving = self.starting = None
            case ["docker", "run"]:
                self.starting = command[command.index("--model-path") + 1]
            case ["docker", "logs"]:
                out = "CUDA out of memory"
        return SimpleNamespace(returncode=0, stdout=out, stderr="")

    def service(self):
        machine = self

        class Service:
            def server_info(self):
                if machine.starting and not machine.crash:
                    machine.boot -= 1
                    if machine.boot <= 0:
                        machine.serving, machine.starting = machine.starting, None
                if machine.serving is None:
                    raise OSError("injoignable")
                return {"model_path": machine.serving}
        return Service()


def spec(model):
    return ServerSpec(model, "image", ("-p", "30000:30000"), ("serve", "--model-path", model))


def pilot(machine, **options):
    return Servers({m: spec(m) for m in ("gemma", "qwen")}, machine.service,
                   run=machine.run, sleep=lambda s: None, log=lambda t: None, **options)


def test_the_served_model_is_kept_and_another_is_launched_in_its_place():
    machine = Machine(serving="gemma")
    servers = pilot(machine)
    first = servers.service
    assert servers.ensure("gemma") is first and machine.commands == []
    service = servers.ensure("qwen")
    assert service is not first and servers.served() == "qwen"  # un service neuf
    assert ["docker", "stop", "abc123"] in machine.commands
    launched = next(c for c in machine.commands if c[:2] == ["docker", "run"])
    assert launched[:5] == ["docker", "run", "-d", "--name", CONTAINER]
    assert launched[-3:] == ["serve", "--model-path", "qwen"]


def test_a_server_that_stops_or_an_unknown_model_is_an_error():
    with pytest.raises(RuntimeError, match="CUDA out of memory"):
        pilot(Machine(serving="gemma", crash=True)).ensure("qwen")
    with pytest.raises(ValueError, match="pas de serveur décrit"):
        pilot(Machine()).ensure("mistral")
    clock = iter(range(0, 10000, 100))
    with pytest.raises(RuntimeError, match="ne répond pas"):
        pilot(Machine(boot=10 ** 6), clock=lambda: next(clock), timeout=500).ensure("qwen")


def test_the_repository_servers_are_those_of_the_player_and_the_judge():
    specs = load_servers(SERVERS)
    for fiche in ("gemma-4-26b-a4b.toml", "qwen3.8-27b-int4.toml"):
        model = ModelSheet.load(DATA_DIR / "modeles" / fiche).model
        assert model in specs and model in specs[model].command
