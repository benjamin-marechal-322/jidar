"""Les scripts d'expérience qui construisent des copies et des questions avec
le vrai participant LLM tournent encore, sur le double du service (sans
serveur) : un changement du protocole ou du participant les casserait sans
bruit, puisqu'ils ne se lancent qu'avec un serveur. Et le relais des
expériences (`exps/relai.py`), sur un dossier temporaire."""

import json
import sys
import time
from pathlib import Path

import pytest

from jidar.inference import FakeInferenceService
from jidar.optimisation.juge import SECTIONS


def judge_answer(text: str) -> str:
    """Une réponse du juge qui suit la contrainte du rapport : `text` dans
    chacun de ses paragraphes, puis l'en-tête des notes."""
    return "".join(f"{section} : {text}\n\n" for section in SECTIONS) + "Notes :\n"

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


@pytest.fixture
def relai(tmp_path, monkeypatch):
    """Le relais, ses chemins redirigés vers un dossier temporaire, avec deux
    scripts : `lent.py` (1 s, puis écrit `fini`) et `echo.py`."""
    monkeypatch.syspath_prepend(str(EXPS))
    import relai as module

    exps = tmp_path / "exps"
    (exps / "jobs").mkdir(parents=True)
    monkeypatch.setattr(module, "EXPS", exps)
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(module, "JOBS", exps / "jobs")
    (exps / "lent.py").write_text(
        "import pathlib, time\nprint('début')\ntime.sleep(1)\n"
        f"pathlib.Path({str(tmp_path / 'fini')!r}).write_text('oui')\n", encoding="utf-8")
    (exps / "echo.py").write_text("import sys\nprint(sys.argv[1:])\n", encoding="utf-8")
    return module


def job(relai, name, **spec):
    path = relai.JOBS / f"{name}.json"
    path.write_text(json.dumps(spec), encoding="utf-8")
    return path


def done(path):
    return json.loads(path.with_suffix(".done").read_text(encoding="utf-8"))


def test_the_relay_runs_a_job_and_logs_its_output(relai):
    path = job(relai, "a", script="echo.py", args=["--x", "1"])
    relai.run(path)
    assert path.with_suffix(".log").read_text(encoding="utf-8") == "['--x', '1']\n"
    assert done(path)["code"] == 0


@pytest.mark.parametrize("spec, message", [
    ({"script": "lent.py", "delai": "600"}, "délai"),
    ({"script": "lent.py", "delai": True}, "délai"),
    ({"script": "lent.py", "delai": 0}, "délai"),
    ({"script": "echo.py", "args": "--x"}, "arguments"),
    ({"script": "echo.py", "args": [1]}, "arguments"),
    ({"script": "../lent.py"}, "script refusé"),
])
def test_a_malformed_job_is_refused_before_anything_runs(relai, monkeypatch, spec, message):
    def popen(*args, **kwargs):
        raise AssertionError("lancé")

    monkeypatch.setattr(relai.subprocess, "Popen", popen)
    with pytest.raises(ValueError, match=message):
        relai.run(job(relai, "b", **spec))


def test_the_relay_refuses_to_run_itself(relai, monkeypatch):
    (relai.EXPS / "relai.py").write_text("", encoding="utf-8")
    monkeypatch.setattr(relai, "__file__", str(relai.EXPS / "relai.py"))
    with pytest.raises(ValueError, match="script refusé"):
        relai.run(job(relai, "c", script="relai.py"))


def test_a_job_past_its_delay_is_stopped(relai, tmp_path):
    path = job(relai, "d", script="lent.py", delai=0.3)
    relai.run(path)
    assert done(path)["delai_depasse"] is True
    assert path.with_suffix(".log").read_text(encoding="utf-8") == "début\n"  # sans tampon
    time.sleep(1.5)
    assert not (tmp_path / "fini").exists()  # arrêtée, pas orpheline


def test_an_error_of_the_relay_stops_the_job_too(relai, tmp_path, monkeypatch):
    def heartbeat(doing=""):
        raise OSError("disque plein")

    monkeypatch.setattr(relai, "heartbeat", heartbeat)
    with pytest.raises(OSError):
        relai.run(job(relai, "e", script="lent.py"))
    time.sleep(1.5)
    assert not (tmp_path / "fini").exists()


@pytest.fixture
def ecarts(monkeypatch):
    """Les mesures d'écarts de `exps/cache_ecarts` (fonctions pures)."""
    monkeypatch.syspath_prepend(str(EXPS / "cache_ecarts"))
    import ecarts as module

    return module


def test_total_variation_counts_missing_tokens_as_zero(ecarts):
    import math

    a = {"1": math.log(0.75), "2": math.log(0.25)}
    b = {"1": math.log(0.5), "3": math.log(0.5)}
    assert ecarts.total_variation(a, b) == pytest.approx(0.5 * (0.25 + 0.25 + 0.5))
    assert ecarts.total_variation(a, a) == 0.0


def test_compare_signs_the_shift_and_counts_flips(ecarts):
    import math

    def calc(actual, best):
        top = [{best: math.log(0.6), "x": math.log(0.4)} for _ in actual]
        positions = [102, 103, 104, 105]
        return {"positions": positions, "actual": actual, "top": top, "next": {best: 0.0}}

    reference = calc([-1.0, -2.0, -3.0, -4.0], "a")
    worse = calc([-1.5, -2.5, -3.5, -4.5], "b")
    m = ecarts.compare(reference, worse)
    assert m["delta_mean"] == pytest.approx(-0.5)
    assert m["delta_se"] == pytest.approx(0.0)
    assert m["abs_max"] == pytest.approx(0.5)
    assert m["flips"] == 4 and m["next_tv"] == pytest.approx(1.0)
    bands = ecarts.by_distance(reference, worse, split=100, bounds=(3,))
    assert bands == [("0-3", 1, pytest.approx(0.5)), ("3+", 3, pytest.approx(0.5))]


def test_compare_without_comparable_positions_gives_nan(ecarts):
    import math

    reference = {"actual": [None, -1.0], "top": [None, {"a": 0.0}], "next": {"a": 0.0}}
    other = {"actual": [-1.0, None], "top": [{"a": 0.0}, None], "next": {"a": 0.0}}
    m = ecarts.compare(reference, other)
    assert m["n"] == 0 and math.isnan(m["delta_mean"]) and math.isnan(m["tv_mean"])
    assert m["flips"] == 0 and m["next_tv"] == 0.0



@pytest.fixture
def bench(monkeypatch):
    monkeypatch.syspath_prepend(str(EXPS / "sglang_lot"))
    import bench

    return bench


class FakeClient:
    """Rend les réponses prévues, dans l'ordre, et garde les requêtes reçues."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.sent = []

    def request(self, method, path, body=None):
        self.sent.append((method, path, body))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def test_vllm_mass_counts_only_the_action_numbers_it_was_given(bench):
    top = {"token_id:7": -0.1, "token_id:8": -3.0, "token_id:70": -2.0}
    assert bench.vllm_mass(top, [7, 8, 9]) == pytest.approx(0.9048 + 0.0498, abs=1e-4)
    assert bench.vllm_mass(None, [7]) is None


def test_vllm_group_leaves_cached_tokens_unknown(bench):
    """vLLM annonce des tokens repris du cache faux pour une requête à plusieurs
    prompts : le banc ne les compte pas."""
    choice = {"logprobs": {"top_logprobs": [{"token_id:7": 0.0}]}}
    client = FakeClient({
        "choices": [{**choice, "index": 1}, {**choice, "index": 0}],
        "usage": {"prompt_tokens": 200, "prompt_tokens_details": {"cached_tokens": 90}},
    })
    api = bench.Vllm(client, {"model_path": "m"})
    results = api.score([[1, 2], [1, 3]], [7])
    assert [r["cached_tokens"] for r in results] == [None, None]
    assert [r["mass"] for r in results] == [1.0, 1.0]
    assert client.sent[0][2]["prompt"] == [[1, 2], [1, 3]]
    assert bench.recomputed([{"computed_tokens": None}], 100) == "  (tokens calculés inconnus)"


def test_vllm_single_prompt_reports_its_cache(bench):
    client = FakeClient({
        "choices": [{"index": 0, "logprobs": {"top_logprobs": [{"token_id:8": -0.5}]}}],
        "usage": {"prompt_tokens": 200, "prompt_tokens_details": {"cached_tokens": 190}},
    })
    (result,) = bench.Vllm(client, {"model_path": "m"}).score([1, 2], [7, 8])
    assert (result["prompt_tokens"], result["cached_tokens"]) == (200, 190)
    assert result["mass"] == pytest.approx(0.6065, abs=1e-4)


def test_bench_recognizes_sglang_then_falls_back_to_vllm(bench):
    sglang = FakeClient({"model_path": "g"}, {"model_path": "g"})
    assert isinstance(bench.connect(sglang), bench.Sglang)
    vllm = FakeClient(RuntimeError("404"), {"data": [{"id": "v"}]})
    api = bench.connect(vllm)
    assert isinstance(api, bench.Vllm) and api.name == "v"


def test_the_optimiser_reads_its_games(monkeypatch):
    """Les parties par défaut de l'optimisation : des tables de deux à cinq
    participants, sur des scénarios du dépôt (conception 9.3)."""
    monkeypatch.syspath_prepend(str(EXPS / "optimisation"))
    import optimiser

    games = optimiser.parse_games(optimiser.DEFAULT_GAMES)
    assert [len(game.players) for game in games] == [4, 3, 2, 1]
    assert all(game.scenario.is_file() for game in games)
    assert games[2].key == "pont-des-corbeaux-yoko-xena"
    for wrong in ({"scenario": "inconnu", "joueurs": ["Yoko"]},
                  {"scenario": "train-de-minuit", "joueurs": ["Alice"]},
                  {"scenario": "train-de-minuit", "joueurs": []},
                  {"scenario": "train-de-minuit"}, "train-de-minuit:Yoko"):
        with pytest.raises(ValueError):
            optimiser.parse_games([wrong])


def test_the_optimiser_takes_a_single_parameter_file(monkeypatch, tmp_path):
    """Un seul argument, le fichier des paramètres de l'essai (Benjamin, 4
    décembre) : ses chemins partent de la racine du dépôt, ce qu'il ne dit
    pas prend sa valeur par défaut."""
    monkeypatch.syspath_prepend(str(EXPS / "optimisation"))
    import optimiser

    path = tmp_path / "essai.toml"
    path.write_text('dossier = "exps/optimisation/resultats/x"\nduree = 600\n'
                    'depart = ["exps/optimisation/depart/pense-bete"]\n'
                    '[[parties]]\nscenario = "marche-aux-souvenirs"\njoueurs = ["Zorro"]\n',
                    encoding="utf-8")
    params = optimiser.load_parameters(path)
    assert params.duree == 600 and params.series == 3 and params.telemetrie
    assert params.path(params.dossier) == EXPS / "optimisation" / "resultats" / "x"
    assert params.path(params.depart[0]).is_dir()
    assert params.path(params.fiche).is_file() and params.juge is None
    assert [g.key for g in optimiser.parse_games(params.parties)] == [
        "marche-aux-souvenirs-zorro"]


def test_a_wrong_parameter_file_stops_the_optimiser(monkeypatch, tmp_path):
    """Une clé inconnue (une faute de frappe), une clé manquante ou un mauvais
    type arrêtent tout, au lieu d'être ignorés."""
    monkeypatch.syspath_prepend(str(EXPS / "optimisation"))
    import optimiser

    path = tmp_path / "essai.toml"
    for text, message in (('dossier = "x"\nserie = 5\n', "clés inconnues"),
                          ("duree = 600\n", "il manque `dossier`"),
                          ('dossier = "x"\nseries = "5"\n', "`series`"),
                          ('dossier = "x"\ntelemetrie = 1\n', "`telemetrie`"),
                          ('dossier = "x"\ngenerations = true\n', "`generations`"),
                          ('dossier = "x"\ndepart = [1]\n', "`depart`"),
                          ('dossier = "x\n', "essai.toml")):
        path.write_text(text, encoding="utf-8")
        with pytest.raises(ValueError, match=message):
            optimiser.load_parameters(path)
    monkeypatch.setattr("sys.argv", ["optimiser.py", "--dossier", "x"])
    with pytest.raises(SystemExit, match="usage"):
        optimiser.main()


def test_the_parameter_files_of_the_trials_are_readable(monkeypatch):
    """Les fichiers des essais, dans exps/optimisation/essais/ : lisibles, et
    leurs chemins d'entrée existent."""
    monkeypatch.syspath_prepend(str(EXPS / "optimisation"))
    import optimiser

    files = sorted((EXPS / "optimisation" / "essais").glob("*.toml"))
    assert files
    for path in files:
        params = optimiser.load_parameters(path)
        optimiser.parse_games(params.parties)
        for value in (params.fiche, params.juge, params.serveurs, params.carnet):
            assert value is None or params.path(value).is_file(), (path, value)


def test_the_noise_measure_replays_and_judges_a_candidate(monkeypatch, tmp_path, capsys):
    """`exps/optimisation/bruit.py` sur le double du service : chaque partie
    rejouée avec ses graines, chacune jugée plusieurs fois, puis le résumé."""
    import random

    from jidar.optimisation.boucle import seed_candidate
    from jidar.participants.llm import DATA_DIR

    monkeypatch.syspath_prepend(str(EXPS / "optimisation"))
    import bruit

    rng = random.Random(0)

    def generator(text):
        return (judge_answer("R.") if "Tu es un juge expérimenté" in text
                else " bonjour."), True

    def scorer(text, candidates):
        if "Tu es un juge expérimenté" in text:  # toutes les notes à 3
            return {next(c for c in candidates if c.strip() == "3"): 1.0}
        return {"1": 0.9} if rng.random() < 0.9 else {"2": 1.0}

    fake = FakeInferenceService(scorer=scorer, generator=generator)
    monkeypatch.setattr(bruit, "SGLangService", lambda *a, **k: fake)
    monkeypatch.setattr(bruit, "RESULTS", tmp_path)
    seed_candidate(DATA_DIR / "reglages" / "defaut.toml").write(tmp_path / "c")
    monkeypatch.setattr(sys, "argv", ["bruit.py", str(tmp_path / "c"), "--graines", "2",
                                      "--jugements", "2", "--duree", "1",
                                      "--parties", "marche-aux-souvenirs:Zorro"])
    bruit.main()
    out = capsys.readouterr().out
    assert out.count("impressions [3.0, 3.0]") == 2
    assert "marche-aux-souvenirs-zorro : impression 3.00 ± 0.00 entre graines" in out
    results = json.loads(next(tmp_path.glob("bruit-*/resultats.json")).read_text(
        encoding="utf-8"))
    assert [r["graine"] for r in results] == [5000, 5001]


def test_the_rejudging_script_refuses_the_same_folder(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(EXPS / "optimisation"))
    import rejuger

    monkeypatch.setattr("sys.argv", ["rejuger.py", "--source", str(tmp_path),
                                     "--dossier", str(tmp_path)])
    with pytest.raises(SystemExit, match="un autre dossier"):
        rejuger.main()


def test_the_rejudging_script_can_launch_the_judge_server_itself(monkeypatch, tmp_path):
    """Avec `--serveurs`, le script ne demande rien au serveur en place : le
    pilote lancera celui du juge (3 décembre)."""
    monkeypatch.syspath_prepend(str(EXPS / "optimisation"))
    import rejuger

    seen = {}

    def fake_rejudge(source, dest, service, workers, **options):
        seen.update(options)

    monkeypatch.setattr(rejuger, "rejudge", fake_rejudge)
    monkeypatch.setattr(rejuger.SGLangService, "server_info",
                        lambda self: pytest.fail("aucun serveur à interroger"))
    monkeypatch.setattr("sys.argv", [
        "rejuger.py", "--source", str(tmp_path / "a"), "--dossier", str(tmp_path / "b"),
        "--serveurs", str(EXPS / "optimisation" / "serveurs.toml")])
    rejuger.main()
    assert "RedHatAI/Qwen3.8-27B-INT4" in seen["servers"].specs


def test_the_examples_of_the_judge_are_well_formed():
    """Les petits transcripts qui testent le juge (exps/juge/exemples/) :
    leurs clés, des critères du juge, des scénarios et des joueurs du cadre."""
    import tomllib

    from jidar.optimisation.cadre import BRIEFS
    from jidar.optimisation.criteres import KEYS
    from jidar.participants.llm import DATA_DIR

    files = sorted((EXPS / "juge" / "exemples").glob("*.toml"))
    assert files
    required = {"travers", "criteres", "attendu", "bornes", "scenario", "joueurs",
                "secondes", "transcript"}
    for path in files:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        assert required <= set(data) <= required | {"temoin"}, path
        assert data["criteres"] and set(data["criteres"]) <= set(KEYS), path
        assert (DATA_DIR / "scenarios" / f"{data['scenario']}.md").is_file(), path
        assert set(data["joueurs"]) <= set(BRIEFS) - {"Vera"}, path
        assert data["transcript"].strip().startswith("[MJ Vera parle]"), path
        assert set(data["bornes"]) <= set(KEYS) | {"impression"}, path
        assert all(1 <= low <= high <= 5 for low, high in data["bornes"].values()), path


def test_the_judge_script_reads_its_parameters_and_examples(monkeypatch):
    """`exps/juge/juger.py` : ses fichiers de paramètres se lisent, et tous les
    exemples se chargent avec leurs bornes."""
    monkeypatch.syspath_prepend(str(EXPS / "juge"))
    import juger

    for path in sorted((EXPS / "juge" / "essais").glob("*.toml")):
        if path.stem.startswith("detecteurs"):  # ceux de detecter.py
            continue
        params = juger.load_parameters(path)
        assert params.path(params.juge).is_file() and len(params.parties) == 9
        params.report_sampling()
        juger.load_variant(params.path(params.variante) if params.variante else None)
    items = juger.example_items(["*"])
    assert len(items) == len(list((EXPS / "juge" / "exemples").glob("*.toml")))
    assert all(item.bounds and item.overview.startswith("[MJ Vera parle]") for item in items)
    assert [i.name for i in juger.example_items(["02-*"])] == [
        "exemple-02-mj-decouvre-a-la-place", "exemple-02-temoin"]
    with pytest.raises(ValueError, match="aucun exemple"):
        juger.example_items(["99-*"])


def test_the_judge_script_puts_the_notes_against_their_bounds(monkeypatch, tmp_path):
    """Le résumé : pour chaque exemple, les notes des critères visés et leurs
    bornes (✗ hors bornes) ; pour chaque partie, l'ancienne et la nouvelle
    impression."""
    monkeypatch.syspath_prepend(str(EXPS / "juge"))
    import juger

    from jidar.optimisation.criteres import KEYS
    from jidar.optimisation.juge import Verdict

    scores = {key: 4.0 for key in KEYS} | {"mj_laisse": 2.5}
    verdict = Verdict("r", scores, {}, 3.2)
    example = juger.Item("exemple-x", Path("s.md"), ["Yoko"], 10.0, "o",
                         {"mj_laisse": [1, 3], "rythme": [1, 3]})
    game = juger.Item("partie-g01-01-p", Path("s.md"), ["Yoko"], 10.0, "o", before=4.5)
    results = {name: {"verdict": verdict.to_json(), "secondes": 12.0}
               for name in ("exemple-x", "partie-g01-01-p")}
    text = juger.summary([example, game], results, "Juge : t")
    hot = juger.Parameters("x", tirage_rapport={"temperature": 1.0, "top_k": 20})
    assert (hot.report_sampling().temperature, hot.report_sampling().top_k) == (1.0, 20)
    assert juger.Parameters("x").report_sampling().temperature == 0.3
    assert "0 sur 1 dans les bornes" in text
    assert "mj_laisse 2.50 [1–3], rythme 4.00 [1–3] ✗" in text
    assert "| g01-01-p | 4.50 | 3.20 | 4.00 | 3.62 | 4.00 | 4.00 | 12 s |" in text
    for wrong in ('dossier = "x"\nreflexions = 1\n', 'rapports = 3\n',
                  'dossier = "x"\nreflexion = "oui"\n', 'dossier = "x"\nparties = [1]\n',
                  'dossier = "x"\ntirage_rapport = { temperatur = 1.0 }\n'):
        path = tmp_path / "p.toml"
        path.write_text(wrong, encoding="utf-8")
        with pytest.raises(ValueError):
            juger.load_parameters(path)


def test_a_variant_of_the_judge_is_checked(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(EXPS / "juge"))
    import juger

    v2 = juger.load_variant(EXPS / "juge" / "variantes" / "v2.toml")
    assert v2.measures and "Points à vérifier" in v2.system
    assert "un joueur réservé qui attend qu'on lui donne la parole doit la recevoir" in v2.system
    assert not juger.load_variant(None).measures
    for wrong in ('mesure = true\n', '[criteres]\nmj_mener = "x"\n'):
        path = tmp_path / "v.toml"
        path.write_text(wrong, encoding="utf-8")
        with pytest.raises(ValueError):
            juger.load_variant(path)


def test_the_detectors_of_the_judge(monkeypatch):
    """`exps/juge/detecter.py` : un détecteur par travers, chacun ses propres
    éléments, avec et sans le travers ; une question, ses analyses et la
    probabilité de « oui » lue après chacune, sur le double du serveur."""
    monkeypatch.syspath_prepend(str(EXPS / "juge"))
    import detecter

    from jidar.inference import FakeInferenceService
    from jidar.optimisation.cadre import BRIEFS
    from jidar.participants.llm import DATA_DIR, ModelSheet

    detectors = detecter.load_detectors()
    assert len(detectors) == 18
    for detector in detectors:
        expected = [e.expected for e in detector.elements]
        assert expected.count("oui") >= 3 and expected.count("non") >= 3, detector.key
        assert "Yoko" not in detector.question and "Zorro" not in detector.question
        for element in detector.elements:
            item = element.item
            assert item.scenario.is_file() and set(item.players) <= set(BRIEFS) - {"Vera"}
            assert item.overview.startswith("[MJ Vera parle]"), (detector.key, element.name)
    params = detecter.load_parameters(EXPS / "juge" / "essais" / "detecteurs.toml")
    assert params.tirages == 5 and not params.mesures

    def scorer(text, candidates):
        return {candidates[0]: 0.6, candidates[1]: 0.2}

    fake = FakeInferenceService(scorer=scorer,
                                generator=lambda text: ("Zorro se tait.\n\nRéponse :", True))
    sheet = ModelSheet.load(DATA_DIR / "modeles" / "gemma-4-26b-a4b.toml")
    muet = next(d for d in detectors if d.key == "joueur_muet")
    element = muet.elements[0]
    records = {}
    found = detecter.ask(fake, sheet, muet.question, element.item, 3, True,
                         lambda i, text: records.setdefault(i, text))
    assert len(found["tirages"]) == 3 and found["oui"] is not None
    assert sorted(records) == [1, 2, 3] and records[1].startswith("Zorro se tait.")
    prompt = next(c for c in fake.calls if c.kind == "generate").texts[0]
    assert "## La question\n\nUn joueur présent à la table" in prompt
    assert "Zorro 0 % (aucune intervention)" in prompt  # les mesures demandées
    results = {f"joueur_muet/{e.name}": {"oui": 0.9 if e.expected == "oui" else 0.7,
                                         "sans_analyse": 0.5} for e in muet.elements}
    text = detecter.summary([muet], results)
    assert "| joueur_muet | 3 sur 6 |" in text and "Réponses justes : 3 sur 6." in text
    assert detecter.right("non", 0.3) and not detecter.right("non", 0.7)


def test_a_detector_can_think_before_its_analysis(monkeypatch):
    """En mode réflexion : le bloc de pensée vide rouvert, la réflexion avant
    l'analyse, gardée avec elle ; la lecture sans analyse reste sans."""
    monkeypatch.syspath_prepend(str(EXPS / "juge"))
    from dataclasses import replace

    import detecter

    from jidar.inference import FakeInferenceService
    from jidar.inference.fake import FAKE_SKELETON
    from jidar.participants.llm import DATA_DIR, ModelSheet

    skeleton = replace(FAKE_SKELETON, user_to_assistant="\n</utilisateur><reponse>\n"
                                                        "<think>\n\n</think>\n\n")

    def generator(text):
        if text.endswith("<think>\n"):
            return "Hmm, non, en fait si.</think>\n\n", True
        return "Le travers est là.\n\nRéponse :", True

    fake = FakeInferenceService(scorer=lambda text, c: {c[0]: 0.9, c[1]: 0.1},
                                generator=generator, skeleton=skeleton)
    sheet = ModelSheet.load(DATA_DIR / "modeles" / "gemma-4-26b-a4b.toml")
    muet = next(d for d in detecter.load_detectors() if d.key == "joueur_muet")
    records = {}
    detecter.ask(fake, sheet, muet.question, muet.elements[0].item, 1, False,
                 lambda i, text: records.setdefault(i, text), thinking=100)
    assert records[1].startswith("<think>\nHmm, non, en fait si.</think>\n\nLe travers")
    think, analysis = [c for c in fake.calls if c.kind == "generate"]
    assert "Reasoning effort is set to xhigh" in think.texts[0]
    straight = [c for c in fake.calls if c.kind == "score"][-1]
    assert straight.texts[0].endswith("<think>\n\n</think>\n\nRéponse :")
    params = detecter.load_parameters(EXPS / "juge" / "essais" / "detecteurs-reflexion.toml")
    assert params.reflexion == 6000 and params.effort == "xhigh"




def test_a_third_draw_settles_a_disagreement(monkeypatch):
    """`departage` : un tirage de plus quand les premiers sont de part et
    d'autre de 0,5 ; aucun s'ils sont d'accord."""
    monkeypatch.syspath_prepend(str(EXPS / "juge"))
    import detecter

    from jidar.inference import FakeInferenceService
    from jidar.participants.llm import DATA_DIR, ModelSheet

    sheet = ModelSheet.load(DATA_DIR / "modeles" / "gemma-4-26b-a4b.toml")
    item = next(d for d in detecter.load_detectors() if d.key == "joueur_muet").elements[0].item

    def scorer(text, candidates):  # « non » après l'analyse B, « oui » sinon
        p = 0.1 if text.endswith("B.\n\nRéponse :") else 0.9
        return {candidates[0]: p, candidates[1]: 1 - p}

    for analyses, draws in (("ABC", 3), ("AAA", 2)):
        texts = iter(analyses)

        def generator(text, texts=texts):
            return f"{next(texts)}.\n\nRéponse :", True

        fake = FakeInferenceService(scorer=scorer, generator=generator)
        found = detecter.ask(fake, sheet, "Une question ?", item, 2, False, lambda i, t: None,
                             tiebreak=True)
        assert len(found["tirages"]) == draws and found["oui"] > 0.5
    assert detecter.disagree([0.9, 0.1]) and not detecter.disagree([0.9, 0.7])
    path = EXPS / "juge" / "essais" / "detecteurs-departage-parties.toml"
    params = detecter.load_parameters(path)
    assert params.departage and params.tirages == 2 and params.effort_of("silences") == "xhigh"


def test_detectors_can_be_asked_together(monkeypatch, tmp_path):
    """`groupes` : les questions d'un groupe dans un seul message, une seule
    réflexion par tirage, puis question après question son titre, son
    analyse, la probabilité de « oui » et la réponse la plus probable ; sur
    les parties, chaque partie posée une fois pour tout le groupe."""
    monkeypatch.syspath_prepend(str(EXPS / "juge"))
    from dataclasses import replace

    import detecter

    from jidar.inference import FakeInferenceService
    from jidar.inference.fake import FAKE_SKELETON
    from jidar.participants.llm import DATA_DIR, ModelSheet

    skeleton = replace(FAKE_SKELETON, user_to_assistant="\n</utilisateur><reponse>\n"
                                                        "<think>\n\n</think>\n\n")

    def generator(text):
        if text.endswith("<think>\n"):
            return "Je relis tout.</think>\n\n", True
        return "Voici ce que j'en pense.\n\nRéponse :", True

    def scorer(text, candidates):  # « oui » sur la première question, « non » ensuite
        first = "### 2." not in text.rpartition("</think>")[2]
        return {candidates[0]: 0.8, candidates[1]: 0.2} if first else {candidates[0]: 0.1,
                                                                         candidates[1]: 0.9}

    fake = FakeInferenceService(scorer=scorer, generator=generator, skeleton=skeleton)
    sheet = ModelSheet.load(DATA_DIR / "modeles" / "gemma-4-26b-a4b.toml")
    detectors = {d.key: d for d in detecter.load_detectors(["joueur_muet", "silences"])}
    group = [detectors["joueur_muet"], detectors["silences"]]
    records = {}
    found = detecter.ask_group(fake, sheet, group, group[0].elements[0].item, 2, False,
                               lambda i, text: records.setdefault(i, text), thinking=100)
    assert set(found) == {"joueur_muet", "silences"}
    assert len(found["joueur_muet"]["tirages"]) == 2 and found["joueur_muet"]["oui"] > 0.5
    assert found["silences"]["oui"] < 0.5
    text = records[1]
    assert text.startswith("<think>\nJe relis tout.</think>\n\n### 1. ")
    assert "Réponse : oui — P(oui)" in text and "\n\n### 2. " in text
    assert text.endswith(" non — P(oui) = 0.100")
    generations = [c for c in fake.calls if c.kind == "generate"]
    assert len(generations) == 2 * 3  # par tirage : la réflexion, puis une analyse par question
    prompt = generations[0].texts[0]
    assert "## Les questions\n\n1. **" in prompt and "\n\n2. **" in prompt
    assert "On te pose plusieurs questions" in prompt
    assert "On te pose une seule question" not in prompt

    games = [detecter.Detector(d.key, d.travers, d.question, [
        detecter.Element("partie-a", "oui", d.elements[0].item),
        detecter.Element("partie-b", "non", d.elements[1].item)]) for d in group]
    units = detecter.group_units([games], games=True)
    assert [(u[1].name, [d.key for d, _ in u[2]]) for u in units] == [
        ("groupe1-partie-a", ["joueur_muet", "silences"]),
        ("groupe1-partie-b", ["joueur_muet", "silences"])]
    units = detecter.group_units([group], games=False)
    assert len(units) == sum(len(d.elements) for d in group)
    assert all(len(u[2]) == 1 and u[0] == group for u in units)

    for name in ("detecteurs-ensemble-parties", "detecteurs-ensemble-elements"):
        params = detecter.load_parameters(EXPS / "juge" / "essais" / f"{name}.toml")
        assert len(params.groupes) == 1 and len(params.groupes[0]) == 18
        assert set(params.groupes[0]) == {d.key for d in detecter.load_detectors()}
    mixed = detecter.load_parameters(EXPS / "juge" / "essais" / "detecteurs-mixte-parties.toml")
    assert mixed.effort_of("savent_trop") == "xhigh" and mixed.effort_of("roman") == "medium"
    for bad in ('groupes = [["silences"], ["silences"]]',
                'groupes = [["silences"]]\ndetecteurs = ["relance"]', "groupes = [[]]",
                'efforts = { silences = "énorme" }',
                'groupes = [["silences"]]\nefforts = { silences = "xhigh" }'):
        path = tmp_path / "essai.toml"
        path.write_text(f'dossier = "x"\n{bad}\n', encoding="utf-8")
        with pytest.raises(ValueError):
            detecter.load_parameters(path)


def test_the_labels_of_real_games_are_complete(monkeypatch):
    """Les étiquettes des parties réelles (exps/juge/etiquettes.toml) : une
    par détecteur et par partie ; « douteux » ne compte pas dans le score."""
    monkeypatch.syspath_prepend(str(EXPS / "juge"))
    import tomllib

    import detecter

    data = tomllib.loads((EXPS / "juge" / "etiquettes.toml").read_text(encoding="utf-8"))
    keys = {d.key for d in detecter.load_detectors()}
    for game in data["partie"]:
        assert set(game["etiquettes"]) == keys, game["nom"]
        assert all(v["valeur"] in ("oui", "non", "douteux") and v["passage"]
                   for v in game["etiquettes"].values())
    assert not detecter.right("douteux", 0.9) and not detecter.right("douteux", 0.1)
    params = detecter.load_parameters(EXPS / "juge" / "essais" / "detecteurs-parties.toml")
    assert params.etiquettes and params.tirages == 3
