"""Les scripts d'expérience qui construisent des copies et des questions avec
le vrai participant LLM tournent encore, sur le double du service (sans
serveur) : un changement du protocole ou du participant les casserait sans
bruit, puisqu'ils ne se lancent qu'avec un serveur."""

import sys
from pathlib import Path

import pytest

from jidar.inference import FakeInferenceService

EXPS = Path(__file__).resolve().parents[2] / "exps"


@pytest.fixture
def exps_path(monkeypatch):
    for folder in ("qualite_jeu", "participant_llm"):
        monkeypatch.syspath_prepend(str(EXPS / folder))


def test_prompt_agir_builds_its_question(exps_path, monkeypatch, capsys):
    import prompt_agir

    monkeypatch.setattr(sys, "argv", ["prompt_agir.py"])  # sans --url : le double
    prompt_agir.main()
    assert "Actions proposées : ['rien', 'parole', 'baisser_main', 'aparte']" in (
        capsys.readouterr().out
    )


def test_discipline_builds_and_asks_every_situation(exps_path, monkeypatch, capsys):
    import discipline

    monkeypatch.setattr(discipline, "SGLangService", lambda url: FakeInferenceService())
    monkeypatch.setattr(sys, "argv", ["discipline.py", "--generations", "1"])
    discipline.main()
    out = capsys.readouterr().out
    assert all(f"=== {situation.name}" in out for situation in discipline.SITUATIONS)
