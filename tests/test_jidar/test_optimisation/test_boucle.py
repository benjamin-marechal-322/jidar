"""La boucle d'optimisation, sur le double du service (conception 9) : des
candidats de départ, une génération écrite par le générateur, chacun joué et
jugé, le carnet récrit, et la reprise d'une optimisation interrompue."""

import json
import random
import re
import threading

import pytest

import jidar.optimisation.boucle as boucle
from jidar import recording
from jidar.inference import FakeInferenceService, ServerUnreachable, SGLangError
from jidar.optimisation.boucle import Config, Optimisation, seed_candidate, seed_intention
from jidar.optimisation.criteres import KEYS
from jidar.optimisation.evaluation import GameResult, GameSpec
from jidar.optimisation.generateur import candidate_text, visible_settings
from jidar.optimisation.juge import SECTIONS, Verdict
from jidar.optimisation.rejugement import contenders, rejudge
from jidar.participants.llm import DATA_DIR


def judge_answer(text: str) -> str:
    """Une réponse du juge qui suit la contrainte du rapport : `text` dans
    chacun de ses paragraphes, puis l'en-tête des notes."""
    return "".join(f"{section} : {text}\n\n" for section in SECTIONS) + "Notes :\n"


def judged_report(text: str) -> str:
    """Le rapport que garde le verdict d'une réponse `judge_answer(text)`."""
    return judge_answer(text).removesuffix("\n\nNotes :\n")

GEMMA = DATA_DIR / "modeles" / "gemma-4-26b-a4b.toml"
DEFAULT = DATA_DIR / "reglages" / "defaut.toml"
SCENARIOS = [DATA_DIR / "scenarios" / "train-de-minuit.md",
             DATA_DIR / "scenarios" / "station-thalassa.md"]
#: Les joueurs de chaque partie : des tables de trois et de deux.
SEATS = [("Xéna", "Zorro"), ("Yoko",)]


def judged(text, candidates, note=3, overall=None):
    """Les probabilités des réponses du double du juge, à la fin d'une note :
    toute la masse sur `note`, ou sur `overall` pour l'impression."""
    value = overall if overall is not None and text.endswith("- impression :") else note
    return {next(c for c in candidates if c.strip() == str(value)): 1.0}


class Server:
    """Le double du serveur : la table, le juge, le générateur, le carnet."""

    def __init__(self):
        self.rng = random.Random(0)
        self.counts = {"juge": 0, "intentions": 0, "generateur": 0, "carnet": 0}
        self.lock = threading.Lock()  # les candidats s'écrivent en parallèle
        self.fake = FakeInferenceService(scorer=self.score, generator=self.answer)

    def count(self, key):
        with self.lock:
            self.counts[key] += 1
            return self.counts[key]

    def score(self, text, candidates):
        if "Tu es un juge expérimenté" in text:
            return judged(text, candidates)
        return {"1": 0.9} if self.rng.random() < 0.9 else {self.rng.choice("2345"): 1.0}

    def answer(self, text):
        if "Tu es un juge expérimenté" in text:
            self.count("juge")
            return judge_answer("Correct."), True
        if "en écrivant leurs" in text:
            self.count("intentions")
            return self.intentions(text), True
        if "Écris le candidat" in text:
            candidate = seed_candidate(DEFAULT)
            candidate.intention = f"Essai {self.count('generateur')}."
            return candidate_text(candidate), True
        if "Récris le carnet" in text:
            return f"- leçon {self.count('carnet')}", True
        return " bonjour à tous.", True

    @staticmethod
    def intentions(text):
        """Autant d'intentions que demandé : la première part du mieux classé,
        les autres sont des idées neuves."""
        count = int(re.search(r"décide des (\d+) candidats", text).group(1))
        best = re.search(r"### (\S+) — rang 1", text).group(1)
        return "".join(f"=== INTENTION {n} ===\nPart de : {best if n == 1 else 'rien'}\n"
                       f"Changements : changement {n}.\nAttendu : mieux.\n"
                       for n in range(1, count + 1)) + "=== FIN ===\n"


def config(scenarios=SCENARIOS):
    games = [GameSpec(path, seats) for path, seats in zip(scenarios, SEATS)]
    return Config(str(GEMMA), games, duration=2.0, candidates=2, best=1, series=1, reports=1)


def test_a_seed_is_named_after_its_file_with_its_first_comments_as_intention():
    candidate = seed_candidate(DEFAULT)
    assert (candidate.name, candidate.generation) == ("g00-defaut", 0)
    assert seed_intention(DEFAULT).startswith("Réglages par défaut : ceux de data/")


def test_an_optimisation_runs_its_generations_and_resumes_where_it_was(tmp_path):
    server = Server()
    run = Optimisation.open(tmp_path, server.fake, config(), log=lambda text: None)
    run.run(1, [DEFAULT])
    assert run.names(0) == ["g00-defaut"] and run.names(1) == ["g01-01", "g01-02"]
    assert server.counts == {"juge": 6, "intentions": 1, "generateur": 2, "carnet": 2}
    # chacun réalise l'intention de son rang, part des candidats qu'elle nomme,
    # et garde pour intention ce qu'il dit avoir fait
    g01, g02 = run.candidate("g01-01"), run.candidate("g01-02")
    assert (g01.parents, g02.parents) == (["g00-defaut"], [])
    assert g02.intention.startswith("Essai ")
    assert len(json.loads((tmp_path / "generations" / "g01" / "intentions.json")
                          .read_text(encoding="utf-8"))) == 2
    evaluation = run.evaluation("g01-01")
    assert [g.scenario for g in evaluation.games] == [s.name for s in SCENARIOS]
    assert [g.seed for g in evaluation.games] == [1, 2]
    assert [g.players for g in evaluation.games] == [("Zorro", "Xéna"), ("Yoko",)]
    recorded = tmp_path / "candidats" / "g01-01" / "parties" / "station-thalassa-yoko.json.gz"
    assert recording.read(recorded)["meta"]["joueurs"] == ["Yoko"]
    judged = tmp_path / "candidats" / "g01-01" / "parties" / "station-thalassa-yoko-juge-1.txt"
    expected = judge_answer("Correct.") + "- fluidite : 3.00"
    assert judged.read_text(encoding="utf-8").startswith(expected)
    assert (tmp_path / "carnet.md").read_text(encoding="utf-8") == "- leçon 2"
    assert (tmp_path / "generations" / "g01" / "g01-01-1.txt").exists()
    summary = (tmp_path / "resume.md").read_text(encoding="utf-8")
    assert "| g01-02 |" in summary and "- leçon 2" in summary

    # interrompue au milieu d'une évaluation : seule la partie manquante est jouée
    path = tmp_path / "candidats" / "g01-02" / "evaluation.json"
    games = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps(games[:1]), encoding="utf-8")
    (tmp_path / "carnets" / "g01.md").unlink()
    again = Optimisation.open(tmp_path, server.fake, log=lambda text: None)
    again.run(1, [DEFAULT])
    assert server.counts == {"juge": 7, "intentions": 1, "generateur": 2, "carnet": 3}


def test_a_seed_from_another_optimisation_keeps_its_name(tmp_path):
    candidate = seed_candidate(DEFAULT)
    candidate.write(tmp_path / "g00-pense-bete")
    candidate.write(tmp_path / "g07-02")
    assert seed_candidate(tmp_path / "g00-pense-bete").name == "g00-pense-bete"
    assert seed_candidate(tmp_path / "g07-02").name == "g00-g07-02"


def test_an_optimisation_of_another_frame_is_refused(tmp_path):
    Optimisation.open(tmp_path, Server().fake, config(), log=lambda text: None)
    with pytest.raises(ValueError, match="autre cadre"):
        Optimisation.open(tmp_path, Server().fake, config(SCENARIOS[:1]))


def test_a_failed_game_is_noted_and_the_run_goes_on(tmp_path):
    server = Server()
    run = Optimisation.open(tmp_path, server.fake,
                            config([tmp_path / "absent.md", SCENARIOS[0]]),
                            log=lambda text: None)
    run.run(0, [DEFAULT])
    games = run.evaluation("g00-defaut").games
    assert "partie en échec" in games[0].verdict.error and not games[1].verdict.error
    assert not games[0].stopped  # en échec, pas « trop lente »
    assert "partie en échec" in (tmp_path / "journal.txt").read_text(encoding="utf-8")


def test_a_dead_server_stops_the_run_and_the_game_is_replayed_on_resume(tmp_path,
                                                                         monkeypatch):
    """Le serveur meurt au milieu d'une partie : la boucle s'arrête sans
    noter la partie en cours ; à la reprise, la partie est jouée."""
    server = Server()
    run = Optimisation.open(tmp_path, server.fake, config(), log=lambda text: None)
    real = boucle.play_game

    def flaky(service, *args, **kwargs):
        flaky.calls += 1
        if flaky.calls > 1:
            raise ServerUnreachable("POST /generate : serveur injoignable")
        return real(service, *args, **kwargs)

    flaky.calls = 0
    monkeypatch.setattr(boucle, "play_game", flaky)
    run.run(0, [DEFAULT])
    # seule la première partie est jouée, à juger ; la seconde n'est pas inscrite
    games = run.evaluation("g00-defaut").games
    assert [g.scenario for g in games] == [SCENARIOS[0].name]
    assert games[0].verdict.error == boucle.PENDING
    assert server.counts["juge"] == 0
    assert "serveur injoignable" in (tmp_path / "journal.txt").read_text(encoding="utf-8")

    # le serveur revient : la reprise joue la partie manquante
    monkeypatch.undo()
    again = Optimisation.open(tmp_path, server.fake, log=lambda text: None)
    again.run(0, [DEFAULT])
    games = again.evaluation("g00-defaut").games
    assert [g.scenario for g in games] == [s.name for s in SCENARIOS]
    assert not any(g.verdict.error for g in games)
    assert server.counts["juge"] == 2


def test_a_game_noted_in_failure_is_replayed_on_resume(tmp_path):
    """Une partie inscrite en échec (panne du serveur, défaut corrigé depuis)
    est rejouée à la reprise et remplacée ; une partie échouée au juge ne
    l'est pas."""
    server = Server()
    run = Optimisation.open(tmp_path, server.fake, config(), log=lambda text: None)
    run.run(0, [DEFAULT])
    assert server.counts["juge"] == 2

    # l'état d'un dossier après une panne : une partie en échec, une jugée
    # d'un juge illisible
    results = [
        GameResult(SCENARIOS[0].name, 1, 0.0, 1.0, True,
                   Verdict(error="partie en échec : SGLangError('POST /detokenize : "
                                 "serveur injoignable ou réponse coupée')"), ("Zorro", "Xéna")),
        GameResult(SCENARIOS[1].name, 2, 2.0, 3.0, False,
                   Verdict(error="réponse du juge sans « criteres »"), ("Yoko",)),
    ]
    path = tmp_path / "candidats" / "g00-defaut" / "evaluation.json"
    path.write_text(json.dumps([g.to_json() for g in results], ensure_ascii=False),
                    encoding="utf-8")

    again = Optimisation.open(tmp_path, server.fake, log=lambda text: None)
    again.run(0, [DEFAULT])
    games = again.evaluation("g00-defaut").games
    assert [g.scenario for g in games] == [s.name for s in SCENARIOS]
    assert not games[0].verdict.error  # rejouée et jugée à la place de l'échec
    assert games[1].verdict.error == "réponse du juge sans « criteres »"
    assert server.counts["juge"] == 3


class Stubborn(Server):
    """Un générateur qui ne répond jamais dans le format."""

    def answer(self, text):
        if "Écris le candidat" in text:
            self.count("generateur")
            return "Je propose de mieux faire.", True
        return super().answer(text)


def test_an_abandoned_candidate_is_not_tried_again_on_resume(tmp_path):
    server = Stubborn()
    run = Optimisation.open(tmp_path, server.fake, config(SCENARIOS[:1]), log=lambda text: None)
    run.run(1, [DEFAULT])
    assert run.names(1) == [] and server.counts["generateur"] == 6  # trois essais chacun
    assert not list((tmp_path / "candidats").glob("*.essai"))
    assert "hors contrainte" in (tmp_path / "generations" / "g01" / "g01-01.abandon").read_text(
        encoding="utf-8")
    Optimisation.open(tmp_path, server.fake, log=lambda text: None).run(1, [DEFAULT])
    assert server.counts["generateur"] == 6


def test_the_frame_refuses_repeated_or_missing_games_and_old_folders():
    with pytest.raises(ValueError, match="répétées"):
        Config(str(GEMMA), [GameSpec(SCENARIOS[0], ("Yoko",))] * 2)
    with pytest.raises(ValueError, match="absentes"):
        Config(str(GEMMA), [])
    with pytest.raises(ValueError, match="joueurs invalides"):
        GameSpec(SCENARIOS[0], ("Alice",))
    with pytest.raises(ValueError, match="dossier neuf"):
        Config.from_json({"fiche": str(GEMMA), "scenarios": [str(SCENARIOS[0])]})
    frame = config()
    assert Config.from_json(json.loads(json.dumps(frame.to_json()))) == frame


def test_an_invalid_seed_stops_the_run_at_once_and_leaves_nothing(tmp_path):
    bad = tmp_path / "depart" / "casse"
    candidate = seed_candidate(DEFAULT)
    candidate.settings["exposants"]["penser"] = 2.0
    candidate.write(bad)
    run = Optimisation.open(tmp_path / "opt", Server().fake, config(), log=lambda text: None)
    with pytest.raises(ValueError, match="départ invalide"):
        run.run(0, [bad])
    assert run.names() == [] and not list((tmp_path / "opt" / "candidats").iterdir())


def test_raw_answers_of_a_resumed_generation_do_not_overwrite_the_earlier_ones(tmp_path):
    server = Stubborn()
    run = Optimisation.open(tmp_path, server.fake, config(SCENARIOS[:1]), log=lambda text: None)
    ask = run._asker(tmp_path / "reponses", "g01-01", 100, boucle.GENERATOR_SAMPLING)
    ask("s", "Écris le candidat")
    ask("s", "Écris le candidat")
    again = run._asker(tmp_path / "reponses", "g01-01", 100, boucle.GENERATOR_SAMPLING)
    again("s", "Écris le candidat")
    assert sorted(p.name for p in (tmp_path / "reponses").iterdir()) == [
        "g01-01-1.txt", "g01-01-2.txt", "g01-01-3.txt"]


class Listening(Server):
    """Un double qui garde les demandes faites au générateur."""

    def __init__(self):
        super().__init__()
        self.asked = []

    def answer(self, text):
        if "Écris le candidat" in text:
            self.asked.append(text)
        return super().answer(text)


def test_the_generator_sees_the_best_and_the_worst_for_contrast(tmp_path):
    server = Listening()
    frame = Config(str(GEMMA), [GameSpec(SCENARIOS[0], ("Yoko",))], duration=1.0,
                   candidates=1, best=1, contrast=1)
    run = Optimisation.open(tmp_path, server.fake, frame, log=lambda text: None)
    run.run(1, [DEFAULT, DATA_DIR / "reglages" / "essai-c15.toml"])
    order = run.ranked(run.evaluated(until=1))
    [asked] = server.asked
    best, worst = order
    assert f"### {best} — rang 1" in asked
    assert asked.index("## Pour contraste") < asked.index(f"### {worst} — rang 2")
    assert run.candidate("g01-01").parents == [best]


def test_the_best_candidates_replay_a_series_each_generation_up_to_the_cap(tmp_path):
    """Au début de chaque génération, les meilleurs rejouent une série de
    parties, d'autres graines, jusqu'au plafond ; leurs notes portent sur
    toutes leurs parties, et une reprise finit les mêmes rejeux."""
    server = Server()
    frame = Config(str(GEMMA), [GameSpec(SCENARIOS[0], ("Yoko",)),
                                GameSpec(SCENARIOS[1], ("Zorro",))],
                   duration=1.0, candidates=1, best=1, contrast=0, series=2)
    run = Optimisation.open(tmp_path, server.fake, frame, log=lambda text: None)
    run.run(2, [DEFAULT])
    seed = run.evaluation("g00-defaut")
    assert [(g.series, g.seed) for g in seed.games] == [(0, 1), (0, 2), (1, 1001), (1, 1002)]
    assert run.series_done(seed) == 2
    assert (tmp_path / "candidats" / "g00-defaut" / "parties" /
            "train-de-minuit-yoko-s1.json.gz").exists()
    planned = json.loads((tmp_path / "generations" / "g01" / "rejeux.json").read_text(
        encoding="utf-8"))
    assert planned == [{"candidat": "g00-defaut", "serie": 1}]
    # génération 2 : le meilleur (g00-defaut ou g01-01) rejoue s'il le peut,
    # jamais au-delà de deux séries
    for name in run.names():
        assert run.series_done(run.evaluation(name)) <= 2
    judged = server.counts["juge"]
    Optimisation.open(tmp_path, server.fake, log=lambda text: None).run(2, [DEFAULT])
    assert server.counts["juge"] == judged  # rien à refaire
    assert "| parties |" in (tmp_path / "resume.md").read_text(encoding="utf-8")



class Synthesizing(Listening):
    """Un double qui écrit aussi les synthèses des rapports."""

    def __init__(self):
        super().__init__()
        self.syntheses = 0

    def answer(self, text):
        if "Écris la synthèse des rapports" in text:
            self.syntheses += 1
            return (f"Synthèse n° {self.syntheses} : la table tient, la MJ mène bien, "
                    f"Xéna coupe à deux joueurs."), True
        return super().answer(text)


def test_the_generator_sees_a_synthesis_of_the_reports_redone_after_new_games(tmp_path):
    """Chaque candidat montré au générateur a une synthèse de ses rapports,
    gardée dans son dossier et refaite quand il a rejoué (conception 9.4)."""
    server = Synthesizing()
    frame = Config(str(GEMMA), [GameSpec(SCENARIOS[0], ("Yoko",))], duration=1.0,
                   candidates=1, best=1, contrast=0, series=2)
    run = Optimisation.open(tmp_path, server.fake, frame, log=lambda text: None)
    run.run(1, [DEFAULT])
    first = server.asked[0]
    assert "Synthèse des rapports de ses parties : Synthèse n° 1" in first
    assert "— rapport :" not in first
    stored = json.loads((tmp_path / "candidats" / "g00-defaut" / "synthese.json").read_text(
        encoding="utf-8"))
    assert stored["parties"] == 2  # la série rejouée au début de la génération 1 comprise
    # sans partie nouvelle, la synthèse n'est pas refaite
    evaluation = run.evaluation("g00-defaut")
    assert run.synthesis("g00-defaut", evaluation).startswith("Synthèse n° 1")
    assert server.syntheses == 1


def test_without_a_readable_synthesis_the_generator_sees_one_report_per_composition(tmp_path):
    server = Listening()  # répond « bonjour à tous. » à la demande de synthèse
    frame = Config(str(GEMMA), [GameSpec(SCENARIOS[0], ("Yoko",))], duration=1.0,
                   candidates=1, best=1, contrast=0, series=1)
    run = Optimisation.open(tmp_path, server.fake, frame, log=lambda text: None)
    run.run(1, [DEFAULT])
    assert "— rapport : Les tours de parole : Correct. Le MJ : Correct." in server.asked[0]
    assert "synthèse illisible" in (tmp_path / "journal.txt").read_text(encoding="utf-8")


def test_a_series_with_a_failed_game_is_not_done(tmp_path):
    frame = Config(str(GEMMA), [GameSpec(SCENARIOS[0], ("Yoko",)),
                                GameSpec(SCENARIOS[1], ("Zorro",))], duration=1.0)
    run = Optimisation.open(tmp_path, Server().fake, frame, log=lambda text: None)
    ok = Verdict("R.", dict.fromkeys(KEYS, 3), {}, 3)
    failed = Verdict(error="partie en échec : RuntimeError()")
    evaluation = boucle.Evaluation([
        GameResult(SCENARIOS[0].name, 1, 1.0, 1.0, False, ok, ("Yoko",)),
        GameResult(SCENARIOS[1].name, 2, 1.0, 1.0, False, ok, ("Zorro",)),
        GameResult(SCENARIOS[0].name, 1001, 1.0, 1.0, False, ok, ("Yoko",)),
        GameResult(SCENARIOS[1].name, 1002, 0.0, 1.0, False, failed, ("Zorro",))])
    assert run.series_done(evaluation) == 1


def test_a_prompt_too_long_for_the_server_shows_fewer_candidates(tmp_path, monkeypatch):
    server = Listening()
    frame = Config(str(GEMMA), [GameSpec(SCENARIOS[0], ("Yoko",))], duration=1.0,
                   candidates=1, best=2, contrast=1, series=1)
    run = Optimisation.open(tmp_path, server.fake, frame, log=lambda text: None)
    run.run(0, [DEFAULT, DATA_DIR / "reglages" / "essai-c15.toml"])
    evaluations = run.evaluated()
    order = run.ranked(evaluations)
    shown = [boucle.Shown(run.candidate(n), evaluations[n], i + 1) for i, n in enumerate(order)]
    task = boucle.task_text(run.games, frame.duration, frame.factor)

    def size(items):
        context = boucle.context_text(run.notebook(), items, 2, frame.duration)
        return len(server.fake.tokenize(task + context)) + boucle.INTENTIONS_RESERVE
    # assez pour la tâche et un candidat, pas pour deux
    monkeypatch.setattr(boucle, "CONTEXT_TOKENS", boucle.GENERATOR_TOKENS
                        + boucle.CONTEXT_MARGIN + (size(shown[:1]) + size(shown)) // 2)
    run.run(1, [DEFAULT, DATA_DIR / "reglages" / "essai-c15.toml"])
    journal = (tmp_path / "journal.txt").read_text(encoding="utf-8")
    assert "prompt trop long" in journal
    [asked] = server.asked
    assert asked.count("Son texte complet") == 1
    assert len(run.candidate("g01-01").parents) == 1


def test_an_old_frame_keeps_replays_and_contrast_off():
    frame = Config.from_json({"fiche": str(GEMMA), "games": [
        {"scenario": str(SCENARIOS[0]), "joueurs": ["Yoko"]}]})
    assert (frame.series, frame.contrast, frame.reports) == (1, 0, 1)
    assert Config(str(GEMMA), frame.games).reports == 3


def test_the_synthesis_is_redone_after_new_games(tmp_path):
    server = Synthesizing()
    frame = Config(str(GEMMA), [GameSpec(SCENARIOS[0], ("Yoko",))], duration=1.0,
                   candidates=1, best=1, contrast=0, series=1)
    run = Optimisation.open(tmp_path, server.fake, frame, log=lambda text: None)
    run.run(0, [DEFAULT])
    assert run.synthesis("g00-defaut", run.evaluation("g00-defaut")).startswith("Synthèse n° 1")
    run.evaluate("g00-defaut", 1)  # une série de plus, jugée
    run.judge_pending()
    assert run.synthesis("g00-defaut", run.evaluation("g00-defaut")).startswith("Synthèse n° 2")


def test_the_best_of_the_last_generation_replay_too(tmp_path):
    frame = Config(str(GEMMA), [GameSpec(SCENARIOS[0], ("Yoko",))], duration=1.0,
                   candidates=1, best=1, contrast=0, series=2)
    run = Optimisation.open(tmp_path, Server().fake, frame, log=lambda text: None)
    run.run(0, [DEFAULT])
    assert run.series_done(run.evaluation("g00-defaut")) == 2
    assert (tmp_path / "generations" / "g01" / "rejeux.json").exists()
    assert "rejeux finaux terminés" in (tmp_path / "journal.txt").read_text(encoding="utf-8")


def test_llm_warnings_go_to_a_file_not_to_the_console(tmp_path, capsys):
    import logging

    handler = boucle.warnings_to_file(tmp_path / "avertissements.log")
    root = logging.getLogger()
    try:
        logging.getLogger("jidar.participants.llm.participant").warning(
            "vera (1, 1) : masse des numéros possibles 0.108 — la question est mal comprise")
        logging.getLogger("jidar.recording").warning("enregistrement : sortie perdue")
    finally:
        root.removeHandler(handler)
        handler.close()
        for h in [h for h in root.handlers if getattr(h, "jidar_console", False)]:
            root.removeHandler(h)
    err = capsys.readouterr().err
    assert "masse des numéros" not in err and "sortie perdue" in err
    text = (tmp_path / "avertissements.log").read_text(encoding="utf-8")
    assert "masse des numéros" in text and "sortie perdue" in text


def test_a_constraint_refused_by_the_server_falls_back_to_free_answers(tmp_path, monkeypatch):
    server = Server()
    original = server.fake.generate
    refused = []

    def generate(context, suffix, max_tokens, sampling, constraint, deadline, token):
        if constraint is not None and constraint.startswith("=== INTENTION"):
            refused.append(constraint)
            raise SGLangError("POST /generate : HTTP 400 : regex invalide")
        return original(context, suffix, max_tokens, sampling, constraint, deadline, token)
    monkeypatch.setattr(server.fake, "generate", generate)
    run = Optimisation.open(tmp_path, server.fake, config(SCENARIOS[:1]), log=lambda text: None)
    run.run(1, [DEFAULT])
    assert len(refused) == 1 and run.names(1) == ["g01-01", "g01-02"]
    assert "contrainte de réponse refusée" in (tmp_path / "journal.txt").read_text(
        encoding="utf-8")


class Planless(Listening):
    """Un générateur qui ne rend jamais d'intentions dans le format."""

    def answer(self, text):
        if "en écrivant leurs" in text:
            self.count("intentions")
            return "Faisons mieux.", True
        return super().answer(text)


def test_without_valid_intentions_the_candidates_are_written_one_by_one(tmp_path):
    server = Planless()
    run = Optimisation.open(tmp_path, server.fake, config(SCENARIOS[:1]), log=lambda text: None)
    run.run(1, [DEFAULT])
    assert run.names(1) == ["g01-01", "g01-02"] and server.counts["intentions"] == 3
    journal = (tmp_path / "journal.txt").read_text(encoding="utf-8")
    assert journal.count("intentions refusées") == 3 and "écrits un à un" in journal
    assert "- g01-01 : Essai 1." in server.asked[1]  # le second voit le premier
    assert run.candidate("g01-02").parents == ["g00-defaut"]


class Clumsy(Listening):
    """Un générateur dont la première réponse pour g01-02 sort du format."""

    def answer(self, text):
        if "Écris le candidat g01-02" in text and not any("g01-02" in a for a in self.asked):
            self.asked.append(text)
            return "Je propose de mieux faire.", True
        return super().answer(text)


def test_a_faulty_candidate_is_asked_again_with_the_same_intention(tmp_path):
    server = Clumsy()
    run = Optimisation.open(tmp_path, server.fake, config(SCENARIOS[:1]), log=lambda text: None)
    run.run(1, [DEFAULT])
    first, again = [a for a in server.asked if "Écris le candidat g01-02" in a]
    request = first.split("</utilisateur>")[0]  # le prompt, sans la fin du gabarit
    assert again.startswith(request) and "(Ta réponse précédente a été refusée" in again
    assert "réalise l'intention 2" in again and "2. Part de : rien" in again


class Dying(Server):
    """Un serveur qui meurt pendant l'écriture des candidats."""

    def answer(self, text):
        if "Écris le candidat" in text:
            raise ServerUnreachable("POST /generate : serveur injoignable")
        return super().answer(text)


def test_a_dead_server_while_writing_candidates_stops_the_run(tmp_path):
    run = Optimisation.open(tmp_path, Dying().fake, config(SCENARIOS[:1]),
                            log=lambda text: None)
    run.run(1, [DEFAULT])  # s'arrête proprement, sans rien abandonner
    assert "serveur injoignable : arrêt" in (tmp_path / "journal.txt").read_text(
        encoding="utf-8")
    assert run.names(1) == []
    assert not list((tmp_path / "generations" / "g01").glob("*.abandon"))


class Severe(Server):
    """Un autre juge : il met 5 à l'impression."""

    def answer(self, text):
        if "Tu es un juge expérimenté" in text:
            self.count("juge")
            return judge_answer("Rejugée."), True
        return super().answer(text)

    def score(self, text, candidates):
        if "Tu es un juge expérimenté" in text:
            return judged(text, candidates, note=4, overall=5)
        return super().score(text, candidates)


def test_an_optimisation_is_rejudged_in_a_new_folder_without_replaying(tmp_path):
    """Le juge a changé : les parties sont rejugées sur leur enregistrement,
    dans un nouveau dossier, plusieurs à la fois ; l'ancien n'est pas
    touché, une partie en échec le reste, et une reprise ne refait que ce
    qui manque (conception 9.6)."""
    source, dest = tmp_path / "avant", tmp_path / "apres"
    run = Optimisation.open(source, Server().fake, config([tmp_path / "absent.md",
                                                           SCENARIOS[0]]),
                            log=lambda text: None)
    run.run(0, [DEFAULT, DATA_DIR / "reglages" / "essai-c15.toml"])
    before = {n: run.evaluation(n) for n in run.names()}
    server = Severe()
    again = rejudge(source, dest, server.fake, workers=3, log=lambda text: None)
    assert server.counts["juge"] == 2  # une partie jouée par candidat, l'autre en échec
    for name, old in before.items():
        new = again.evaluation(name)
        assert [g.seed for g in new.games] == [g.seed for g in old.games]
        failed, played = new.games
        assert failed == old.games[0] and "partie en échec" in failed.verdict.error
        assert (played.verdict.overall, played.verdict.report) == (5, judged_report("Rejugée."))
        assert played.wall_seconds == old.games[1].wall_seconds
        parties = dest / "candidats" / name / "parties"
        assert (parties / "train-de-minuit-yoko.json.gz").exists()
        assert sorted(p.name for p in parties.glob("*-juge-*.txt")) == [
            "train-de-minuit-yoko-juge-1.txt"]
        assert run.evaluation(name) == old  # l'ancien dossier tel quel
    assert (dest / "resume.md").exists() and (dest / "config.json").exists()
    assert not list(dest.rglob("synthese.json"))
    # une reprise : seul le candidat sans évaluation est rejugé
    (dest / "candidats" / "g00-defaut" / "evaluation.json").unlink()
    rejudge(source, dest, server.fake, log=lambda text: None)
    assert server.counts["juge"] == 3


def test_a_rejudged_optimisation_ranks_with_the_new_notes_and_resumes(tmp_path):
    run = Optimisation.open(tmp_path / "avant", Server().fake, config(),
                            log=lambda text: None)
    run.run(0, [DEFAULT])
    server = Severe()
    again = rejudge(tmp_path / "avant", tmp_path / "apres", server.fake, log=lambda text: None)
    assert again.evaluation("g00-defaut").overall() == 5
    # un autre modèle en juge : sa fiche donne le gabarit de chat
    qwen = DATA_DIR / "modeles" / "qwen3.8-27b-int4.toml"
    other = rejudge(tmp_path / "avant", tmp_path / "qwen", Severe().fake,
                    log=lambda text: None, judge_fiche=qwen, reports=2)
    assert other.evaluation("g00-defaut").overall() == 5
    assert "par RedHatAI/Qwen3.8-27B-INT4, 2 rapports" in (tmp_path / "qwen" / "journal.txt"
                                                           ).read_text(encoding="utf-8")
    # le cadre du nouveau dossier garde le juge, pour la suite
    frame = Config.from_json(json.loads((tmp_path / "qwen" / "config.json").read_text(
        encoding="utf-8")))
    assert (frame.judge, frame.reports) == (str(qwen.resolve()), 2)
    assert "| g00-defaut | 1 |" in (tmp_path / "apres" / "resume.md").read_text(encoding="utf-8")
    assert "rejugement terminé" in (tmp_path / "apres" / "journal.txt").read_text(
        encoding="utf-8")
    # la suite de l'optimisation, dans le nouveau dossier
    again.run(1, [DEFAULT])
    assert again.names(1) == ["g01-01", "g01-02"]


def test_only_the_contenders_are_rejudged_and_the_others_set_aside_for_good(tmp_path):
    """Seuls les prétendants sont rejugés ; les autres sont écartés : ni
    recopiés, ni réécrits, ni rejoués quand l'optimisation se poursuit."""
    source, dest = tmp_path / "avant", tmp_path / "apres"
    run = Optimisation.open(source, Server().fake, config(), log=lambda text: None)
    run.run(1, [DEFAULT, DATA_DIR / "reglages" / "essai-c15.toml"])
    order = run.ranked(run.evaluated())
    keep = contenders(source, 1, ["g01-02"])
    assert keep == [order[0]] + (["g01-02"] if order[0] != "g01-02" else [])
    with pytest.raises(ValueError, match="inconnus"):
        contenders(source, 1, ["g09-09"])
    server = Severe()
    again = rejudge(source, dest, server.fake, log=lambda text: None, keep=keep)
    assert again.names() == sorted(keep)
    aside = set(run.names()) - set(keep)
    assert again.set_aside == aside
    assert not any((dest / "candidats" / name).exists() for name in aside)
    assert server.counts["juge"] == 2 * len(keep)
    with pytest.raises(ValueError, match="d'autres candidats"):
        rejudge(source, dest, server.fake, log=lambda text: None, keep=run.names())
    # la suite : les écartés ne reviennent pas (départs, candidats, rejeux)
    again.run(1, [DEFAULT, DATA_DIR / "reglages" / "essai-c15.toml"])
    assert again.names() == sorted(keep)
    again.run(2, [DEFAULT, DATA_DIR / "reglages" / "essai-c15.toml"])
    assert again.names(2) == ["g02-01", "g02-02"]
    assert not any((dest / "candidats" / name).exists() for name in aside)


class Pilot:
    """Le pilote des serveurs, en double : un seul service sert tout, et le
    pilote note le modèle demandé à chaque étape."""

    def __init__(self, service):
        self.service = service
        self.asked = []

    def ensure(self, model):
        self.asked.append(model)
        return self.service

    def switches(self):
        return [m for i, m in enumerate(self.asked) if i == 0 or self.asked[i - 1] != m]


def test_one_model_plays_and_another_judges_with_two_switches_per_generation(tmp_path):
    """Gemma joue et écrit les candidats, Qwen juge, fait les synthèses et le
    carnet : chaque génération passe une fois de l'un à l'autre, et une
    reprise sans rien à faire ne lance aucun serveur (conception 9.7)."""
    qwen = DATA_DIR / "modeles" / "qwen3.8-27b-int4.toml"
    frame = Config(str(GEMMA), [GameSpec(SCENARIOS[0], ("Yoko",))], duration=1.0,
                   candidates=1, best=1, contrast=0, series=2, reports=1, judge=str(qwen))
    server = Synthesizing()
    pilot = Pilot(server.fake)
    run = Optimisation.open(tmp_path, server.fake, frame, log=lambda text: None,
                            servers=pilot)
    gemma, judge = run.sheet.model, run.judge_sheet.model
    assert judge == "RedHatAI/Qwen3.8-27B-INT4" != gemma
    run.run(2, [DEFAULT])
    replays = [bool(json.loads((tmp_path / "generations" / f"g{g:02d}" / "rejeux.json"
                               ).read_text(encoding="utf-8"))) for g in (1, 2, 3)]
    # chaque génération : les rejeux s'il y en a, puis les nouveaux candidats,
    # chaque fois joués puis jugés ; enfin les rejeux finaux s'il y en a
    expected = [gemma, judge] * (1 + replays[0] + 1 + replays[1] + 1 + replays[2])
    assert pilot.switches() == expected and any(replays)
    assert all(not g.verdict.error for n in run.names() for g in run.evaluation(n).games)
    pilot.asked.clear()
    Optimisation.open(tmp_path, server.fake, log=lambda text: None, servers=pilot).run(
        2, [DEFAULT])
    assert pilot.asked == []


def test_a_judging_error_marks_the_game_failed_and_the_night_goes_on(tmp_path, monkeypatch):
    """Le juge lève une erreur (prompt trop long, enregistrement tronqué…) :
    la partie est notée en échec, la boucle continue, et une reprise la
    rejoue au lieu de buter dessus."""
    server = Server()
    run = Optimisation.open(tmp_path, server.fake, config(), log=lambda text: None)
    real = boucle.judge

    def flaky(*args, **kwargs):
        flaky.calls += 1
        if flaky.calls == 1:
            raise SGLangError("POST /generate : HTTP 400 : trop long")
        return real(*args, **kwargs)

    flaky.calls = 0
    monkeypatch.setattr(boucle, "judge", flaky)
    assert run.run(0, [DEFAULT])
    games = run.evaluation("g00-defaut").games
    assert sum("jugement impossible" in g.verdict.error for g in games) == 1
    assert "jugement en échec" in (tmp_path / "journal.txt").read_text(encoding="utf-8")
    assert run.run(0, [DEFAULT])  # la reprise rejoue la partie et la juge
    assert not any(g.verdict.error for g in run.evaluation("g00-defaut").games)


def test_resuming_a_generation_cut_while_playing_switches_only_once(tmp_path, monkeypatch):
    """Coupée pendant les parties de la génération 1, l'optimisation reprend
    sans juger d'abord ce qui est joué : Gemma finit les parties, puis Qwen
    juge (conception 9.7)."""
    qwen = DATA_DIR / "modeles" / "qwen3.8-27b-int4.toml"
    frame = Config(str(GEMMA), [GameSpec(SCENARIOS[0], ("Yoko",)),
                                GameSpec(SCENARIOS[1], ("Zorro",))], duration=1.0,
                   candidates=1, best=1, contrast=0, series=1, reports=1, judge=str(qwen))
    server = Server()
    pilot = Pilot(server.fake)
    run = Optimisation.open(tmp_path, server.fake, frame, log=lambda text: None,
                            servers=pilot)
    run.run(0, [DEFAULT])
    real = boucle.play_game

    def flaky(*args, **kwargs):
        flaky.calls += 1
        if flaky.calls == 2:
            raise ServerUnreachable("serveur injoignable")
        return real(*args, **kwargs)

    flaky.calls = 0
    monkeypatch.setattr(boucle, "play_game", flaky)
    assert not run.run(1, [DEFAULT])  # coupée après une partie de g01-01
    monkeypatch.undo()
    pilot.asked.clear()
    again = Optimisation.open(tmp_path, server.fake, log=lambda text: None, servers=pilot)
    assert again.run(1, [DEFAULT])
    gemma, judge = again.sheet.model, again.judge_sheet.model
    assert pilot.switches() == [gemma, judge]


def test_the_fixed_settings_are_hidden_from_the_generator_and_given_to_every_candidate(
        tmp_path):
    """Les réglages que le cadre fixe : les départs y sont ramenés, le
    générateur ne les voit pas, chaque candidat les reçoit (conception 9.2)."""
    fixed = {"question": {"forme": "question"},
             "tirage": {"temperature": 1.0, "top_k": 64, "top_p": 0.95},
             "generation": {"tokens_par_segment": 16, "tokens_par_pensee": 16}}
    frame = Config(str(GEMMA), [GameSpec(SCENARIOS[0], ("Yoko",))], duration=1.0,
                   candidates=1, best=1, contrast=0, series=1, reports=1, fixed=fixed)
    class Hidden(Listening):
        """Un générateur qui n'écrit que les réglages qu'on lui montre."""

        def answer(self, text):
            if "Écris le candidat" in text:
                self.asked.append(text)
                candidate = seed_candidate(DEFAULT)
                candidate.settings = visible_settings(candidate.settings, fixed)
                return candidate_text(candidate), True
            return super().answer(text)

    server = Hidden()
    run = Optimisation.open(tmp_path, server.fake, frame, log=lambda text: None)
    run.run(1, [DEFAULT])  # défaut : liste_etat, top_p 1.0, temperature 1.0
    for name in ("g00-defaut", "g01-01"):
        settings = run.candidate(name).settings
        assert settings["question"]["forme"] == "question"
        assert settings["tirage"] == fixed["tirage"]
    [asked] = server.asked
    assert "[tirage]" not in asked and "top_p" not in asked and "liste_etat" not in asked
    assert Config.from_json(json.loads((tmp_path / "config.json").read_text(
        encoding="utf-8"))).fixed == fixed
