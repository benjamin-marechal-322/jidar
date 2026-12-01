"""La table entièrement LLM, jouée en temps virtuel sur le double du service
(conception 9)."""

import random

import pytest

from jidar import recording
from jidar.inference import FakeInferenceService
from jidar.participants.llm import DATA_DIR, ModelSheet
from jidar.table import LLM_TABLE, STEP, play_table, seated, table_participants
from jidar.transcript import render_overview

GEMMA = DATA_DIR / "modeles" / "gemma-4-26b-a4b.toml"
SCENARIO = DATA_DIR / "scenarios" / "train-de-minuit.md"


def service(seed=0):
    rng = random.Random(seed)

    def scorer(text, candidates):
        return {"1": 0.9} if rng.random() < 0.9 else {rng.choice("2345"): 1.0}

    def generator(text):
        return "".join([" bonjour", " à", " tous."][: rng.randrange(1, 4)]), True

    return FakeInferenceService(scorer=scorer, generator=generator)


def test_the_game_master_knows_the_scenario_and_the_players_do_not():
    sheet = ModelSheet.load(GEMMA)
    fake = service()
    llms = table_participants(fake, sheet, SCENARIO, 1)
    assert list(llms) == [p.id for p in LLM_TABLE]
    vera = fake.detokenize(llms["vera"].speech_prompt())
    yoko = fake.detokenize(llms["yoko"].speech_prompt())
    assert "Le Train de minuit" not in vera  # l'en-tête du fichier n'est pas donné
    assert "Ferdinand" in vera and "Ferdinand" not in yoko


def test_a_game_is_played_for_its_duration_and_recorded(tmp_path):
    sheet = ModelSheet.load(GEMMA, DATA_DIR / "reglages" / "essai-c15.toml")
    path = tmp_path / "partie.json.gz"
    game = play_table(service(), sheet, SCENARIO, 4.0, seed=3, recording=path,
                      meta={"candidat": "C1"})
    assert (game.game_seconds, game.stopped) == (4.0, False)
    assert game.engine.transcript.present.event_index >= 0
    assert game.overview().startswith("[")
    data = recording.read(path)
    meta = data["meta"]
    assert (meta["candidat"], meta["scenario"], meta["graine"]) == ("C1", SCENARIO.name, 3)
    assert (meta["arretee"], meta["duree_atteinte"]) == (False, 4.0)
    assert meta["reglages"]["question"]["forme"] == "question"


@pytest.mark.parametrize("seed", range(6))
def test_the_overview_stops_at_the_present_and_is_rebuilt_from_the_recording(tmp_path, seed):
    """Le juge lit la partie jusqu'au présent : le futur anticipé du moteur
    (spec I.3), au-delà de la durée de jeu, n'y est pas ; et la même vue se
    reconstruit depuis l'enregistrement, pour rejuger sans rejouer."""
    sheet = ModelSheet.load(GEMMA, DATA_DIR / "reglages" / "essai-c15.toml")
    path = tmp_path / "partie.json.gz"
    game = play_table(service(seed), sheet, SCENARIO, 6.0, seed=seed, recording=path)
    transcript = game.engine.transcript
    assert game.overview() == recording.recorded_overview(path) == render_overview(
        transcript.core_until(transcript.present),
        thoughts=recording.thought_notes(game.llms, transcript.present))


def test_a_game_too_slow_in_real_time_is_stopped_within_a_step():
    """La borne est contrôlée à chaque instant du pilote, pas seulement entre
    deux pas : la partie s'arrête dès qu'elle est dépassée, au milieu d'un
    pas ; l'écriture de l'enregistrement ne compte pas."""
    sheet = ModelSheet.load(GEMMA)
    reads = []

    def clock():  # le temps réel passe la borne à la 12e lecture
        reads.append(None)
        return 0.0 if len(reads) < 12 else 100.0
    steps = []
    game = play_table(service(), sheet, SCENARIO, 60.0, wall_limit=1.0, clock=clock,
                      on_step=lambda t, w: steps.append((t, w)))
    assert game.stopped and 0 < game.game_seconds < 60.0
    assert round(game.game_seconds / STEP, 6) % 1 != 0  # au milieu d'un pas
    assert game.wall_seconds == 100.0
    assert steps[-1][0] == game.game_seconds
    assert [t for t, _ in steps[:-1]] == [STEP * (i + 1) for i in range(len(steps) - 1)]


def test_a_game_seats_the_game_master_and_the_named_players(tmp_path):
    sheet = ModelSheet.load(GEMMA)
    path = tmp_path / "partie.json.gz"
    game = play_table(service(), sheet, SCENARIO, 2.0, players=["Walter", "Zorro"],
                      recording=path)
    assert sorted(game.llms) == ["vera", "walter", "zorro"]
    assert list(game.engine.transcript.participants) == ["vera", "zorro", "walter"]
    assert recording.read(path)["meta"]["joueurs"] == ["Zorro", "Walter"]
    assert seated(None) == LLM_TABLE
    for wrong in ([], ["Zorro", "Zorro"], ["Alice"]):
        with pytest.raises(ValueError, match="joueurs invalides"):
            seated(wrong)
