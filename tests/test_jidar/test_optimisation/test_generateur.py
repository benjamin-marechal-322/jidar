"""Le générateur de candidats et le carnet d'enseignements (conception 9)."""

import re
from pathlib import Path

import pytest

from jidar.optimisation.candidat import Candidate
from jidar.optimisation.criteres import KEYS
from jidar.optimisation.evaluation import Evaluation, GameResult, GameSpec
from jidar.optimisation.generateur import (
    Intention,
    Shown,
    answer_pattern,
    bounds_text,
    candidate_request,
    candidate_text,
    context_text,
    evaluation_text,
    frame_problems,
    generate,
    intentions_pattern,
    intentions_text,
    notebook_text,
    parse,
    parse_intentions,
    parse_notebook,
    parse_synthesis,
    plan,
    synthesis_text,
    task_text,
    user_text,
    visible_settings,
)
from jidar.optimisation.juge import Verdict
from jidar.participants.llm import DATA_DIR

GEMMA = DATA_DIR / "modeles" / "gemma-4-26b-a4b.toml"
SCENARIOS = DATA_DIR / "scenarios"


def seed():
    return Candidate.from_settings("g00-defaut", "Les réglages par défaut.",
                                   DATA_DIR / "reglages" / "defaut.toml")


def evaluation(score=3, stopped=False):
    verdict = Verdict("Ça coupe beaucoup.", dict.fromkeys(KEYS, score), {}, score)
    return Evaluation([GameResult("train-de-minuit.md", 1, 63.0, 240.0, stopped, verdict),
                       GameResult("pont.md", 2, 0.0, 1.0, True, Verdict(error="illisible"),
                                  ("Yoko", "Xéna"))])


def test_the_task_describes_everything_a_candidate_holds():
    games = [GameSpec(SCENARIOS / "train-de-minuit.md", ("Walter", "Zorro", "Yoko")),
             GameSpec(SCENARIOS / "pont-des-corbeaux.md", ("Zorro",))]
    task = task_text(games, 120, 2)
    for text in ("Tronc commun", "<agir>", "liste_etat", "rien_ecoute", "lever_main_parle",
                 "tokens_par_pensee", "Walter", "mj_laisse", "2 parties de 120 secondes",
                 "=== PROFIL XÉNA ===",
                 "{autre}", "- train-de-minuit, avec Yoko, Zorro et Walter",
                 "- pont-des-corbeaux, avec Zorro",
                 # ce que fixe le jeu, ce que règle le candidat
                 "fixées par le jeu, pas par le candidat",
                 "- pendant sa propre réplique : ne rien faire (il continue), s'interrompre"):
        assert text in task, text


def test_the_settings_example_suggests_no_exponent_value():
    task = task_text([GameSpec(SCENARIOS / "train-de-minuit.md", ("Yoko",))], 150, 1)
    block = task[task.index("[exposants]"): task.index("[tirage]")]
    assert "lever_main = …" in block and "= 1.0" not in block


def test_a_candidate_reads_back_from_its_own_text():
    candidate = seed()
    again = parse(candidate_text(candidate), "g01-01", ["g00-defaut"], 1)
    assert again.consignes == candidate.consignes and again.profils == candidate.profils
    assert again.settings == candidate.settings
    assert (again.name, again.parents, again.generation) == ("g01-01", ["g00-defaut"], 1)


def test_markers_are_read_without_accents_or_case_and_settings_unfenced():
    text = candidate_text(seed()).replace("=== PROFIL XÉNA ===", "==== Profil Xena ====")
    start = text.index("=== REGLAGES ===\n") + len("=== REGLAGES ===\n")
    end = text.index("=== TRONC COMMUN ===")
    text = text[:start] + "```toml\n" + text[start:end].strip() + "\n```\n" + text[end:]
    assert parse(text, "c", [], 1).profils["Xéna"] == seed().profils["Xéna"]


@pytest.mark.parametrize("change, message", [
    (lambda t: t.replace("=== FIN ===", ""), "inachevée"),
    (lambda t: t.replace("=== SECTION MJ ===", "=== SECTION MJS ==="), "SECTION MJ"),
    (lambda t: t.replace("top_k = 64", "top_k = 500"), "top_k = 500"),
    (lambda t: t.replace("top_k = 64", "top_k = 6.5"), "entier"),
    (lambda t: t.replace("[tirage]", "[hasard]"), "sections"),
    (lambda t: t.replace('rien_silence = "Ne rien faire"', 'rien_silence = "Écouter {autre}"'),
     "rien_silence"),
    (lambda t: t.replace("forme = \"liste_etat\"", "forme = \"libre\""), "forme"),
    (lambda t: t.replace(t[t.index("=== PROFIL WALTER ===") + 22:t.index("=== INTENTION")],
                         "Posé et curieux.\n"), "Walter"),
    (lambda t: t.replace("[question]", "[question"), "TOML"),
])
def test_an_answer_out_of_format_or_frame_is_refused(change, message):
    with pytest.raises(ValueError, match=message):
        parse(change(candidate_text(seed())), "c", [], 1)


def test_frame_problems_lists_every_fault():
    settings = seed().settings
    settings["generation"]["tokens_par_segment"] = 100
    settings["exposants"]["penser"] = 0.0001
    problems = frame_problems(settings)
    assert len(problems) == 2


def test_the_generator_is_asked_again_with_the_error(tmp_path):
    answers = ["n'importe quoi", candidate_text(seed())]
    prompts = []

    def ask(system, user):
        prompts.append(user)
        return answers[len(prompts) - 1]
    candidate, errors = generate(ask, "tâche", "demande", "g01-01", ["g00-defaut"], 1,
                                 tmp_path / "c", GEMMA)
    assert candidate is not None and len(errors) == 1
    assert "refusée" in prompts[1] and errors[0] in prompts[1]
    assert (tmp_path / "c" / "reglages.toml").exists()
    candidate, errors = generate(lambda s, u: "rien", "t", "d", "x", [], 1, tmp_path / "d",
                                 GEMMA)
    assert candidate is None and len(errors) == 2


def test_the_prompt_shows_the_best_with_their_reports_and_what_is_proposed():
    best = seed()
    other = seed()
    other.name, other.intention = "g01-01", "Moins de coupures."
    text = user_text("g01-02", "- un point", [Shown(best, evaluation(4, stopped=True), 1)], 5,
                     [other], 120)
    assert "- un point" in text and "rang 1" in text and "parmi 5" in text
    assert "arrêtée à 63 s de jeu sur 120" in text and "Ça coupe beaucoup." in text
    assert "- pont, avec Yoko et Xéna : impression non jugée (illisible)\n" in text
    assert "train-de-minuit, avec Yoko, Zorro, Xéna et Walter" in text
    assert "g01-01 : Moins de coupures." in text and "Écris le candidat g01-02" in text
    assert "=== SECTION MJ ===" in text
    assert "(vide" in user_text("c", "", [], 0, [], 120)


def test_the_notebook_is_rewritten_from_the_results():
    text = notebook_text(2, [(seed(), evaluation(), 1)], "", 120)
    assert "génération 2" in text and "Les réglages par défaut." in text
    assert parse_notebook("Voici :\n- un\n  - deux\nfin") == "- un\n- deux"
    with pytest.raises(ValueError):
        parse_notebook("rien")


def test_bad_candidates_are_shown_for_contrast_and_the_real_time_limit_is_said():
    bad = seed()
    bad.name = "g00-casse"
    text = user_text("g01-01", "", [Shown(seed(), evaluation(4), 1)], 9, [], 150,
                     [Shown(bad, evaluation(1), 9)])
    assert "## Pour contraste : mal classés" in text and "g00-casse — rang 9" in text
    assert text.index("g00-defaut — rang 1") < text.index("g00-casse")
    assert "contraste" not in user_text("g01-01", "", [], 0, [], 150)
    games = [GameSpec(SCENARIOS / "pont-des-corbeaux.md", ("Zorro",))]
    assert "dépasse sa durée — une table doit tenir le temps réel" in task_text(games, 150, 1)
    assert "dépasse 2,5 fois sa durée" in task_text(games, 150, 2.5)


def test_a_replayed_composition_shows_every_impression_and_one_report():
    def game(seed, overall, report):
        verdict = Verdict(report, dict.fromkeys(KEYS, overall), {}, overall)
        return GameResult("train-de-minuit.md", seed, 150.0, 80.0, False, verdict, ("Yoko",))
    text = evaluation_text(Evaluation([game(1, 4, "Premier."), game(1001, 2, "Second."),
                                       game(2001, 5, "Troisième.")]), 150)
    assert "sur 3 parties" in text
    assert "- train-de-minuit, avec Yoko : impression 4,0 | 2,0 | 5,0 — rapport : Premier." in text
    assert "Second." not in text


def test_the_synthesis_is_asked_from_every_judged_report():
    text = synthesis_text(seed(), evaluation(4, stopped=True), 150)
    assert "Son intention : Les réglages par défaut." in text
    assert ("- train-de-minuit, avec Yoko, Zorro, Xéna et Walter, hasard n° 1, arrêtée à 63 s "
            "de jeu sur 150 — impression 4,0 : Ça coupe beaucoup.") in text
    assert "pont" not in text  # la partie non jugée n'a pas de rapport
    assert parse_synthesis("  Une synthèse\n\nsur deux lignes, assez longue pour compter.  ") \
        == "Une synthèse sur deux lignes, assez longue pour compter."
    with pytest.raises(ValueError):
        parse_synthesis("Rien.")


def test_texts_too_long_are_refused():
    text = candidate_text(seed()).replace("=== SECTION MJ ===\n",
                                          "=== SECTION MJ ===\n" + "Bla. " * 6000)
    with pytest.raises(ValueError, match="trop longs"):
        parse(text, "c", [], 1)


def test_an_answer_refused_by_the_server_is_a_failed_attempt(tmp_path):
    from jidar.inference import ServerUnreachable, SGLangError

    def refused(system, user):
        raise SGLangError("POST /generate : HTTP 400 : trop long")
    candidate, errors = generate(refused, "t", "d", "x", [], 1, tmp_path / "c", GEMMA)
    assert candidate is None and "HTTP 400" in errors[0]

    def dead(system, user):
        raise ServerUnreachable("injoignable")
    with pytest.raises(ServerUnreachable):
        generate(dead, "t", "d", "x", [], 1, tmp_path / "d", GEMMA)


def test_misspelled_setting_names_are_repaired():
    """Gemma écrit « annull_aparte » ou « annuel_aparte » (essai7) : un nom
    proche d'un seul nom attendu et absent est corrigé ; un nom loin de tout
    reste une faute."""
    text = candidate_text(seed()).replace("\nannuler_aparte = 1.0", "\nannull_aparte = 1.0")
    text = text.replace("[tirage]", "[tirages]")
    notes = []
    candidate = parse(text, "c", [], 1, notes)
    assert candidate.settings["exposants"]["annuler_aparte"] == 1.0
    assert "tirage" in candidate.settings
    assert notes == ["[tirages] → [tirage]", "exposants.annull_aparte → exposants.annuler_aparte"]
    far = candidate_text(seed()).replace("\nannuler_aparte = 1.0", "\nautre_chose = 1.0")
    with pytest.raises(ValueError, match="exposants"):
        parse(far, "c", [], 1)


def test_repairs_are_reported_with_the_accepted_candidate(tmp_path):
    text = candidate_text(seed()).replace("\nannuler_aparte = 1.0", "\nannuel_aparte = 1.0")
    candidate, errors = generate(lambda s, u: text, "t", "d", "x", [], 1, tmp_path / "c", GEMMA)
    assert candidate is not None
    assert errors == ["nom de réglage corrigé : exposants.annuel_aparte → exposants.annuler_aparte"]


def test_the_answer_is_constrained_to_the_format_and_the_exact_setting_names():
    """La réponse du générateur est contrainte (SGLang, `regex`) : marqueurs,
    sections et clés exactes, forme des valeurs ; les départs y entrent tous."""
    import re

    from jidar.optimisation.boucle import seed_candidate, seed_paths

    pattern = answer_pattern()
    seeds = seed_paths([Path(__file__).parents[3] / "exps" / "optimisation" / "depart",
                        *sorted((DATA_DIR / "reglages").glob("*.toml"))])
    for path in seeds:
        assert re.fullmatch(pattern, candidate_text(seed_candidate(path))), path
    text = candidate_text(seed())
    for wrong in (text.replace("annuler_aparte = 1.0", "annull_aparte = 1.0"),
                  text.replace("top_k = 64", "top_k = 6.5"),
                  text.replace('forme = "liste_etat"', 'forme = "libre"'),
                  text.replace('rien_silence = "Ne rien faire"', 'rien_silence = "{autre}"'),
                  text.replace("=== SECTION MJ ===\n", "=== SECTION MJ ===\n=== bis ===\n"),
                  text.replace("=== FIN ===", "")):
        assert not re.fullmatch(pattern, wrong)
    assert "\\ " not in pattern  # pas d'espace échappée : l'expression doit aussi plaire à SGLang


# --- la génération en deux temps : les intentions, puis les candidats ---

INTENTIONS = """\
=== INTENTION 1 ===
Part de : g01-02, g00-defaut
Changements : profil de Yoko plus bavard.
Attendu : plus de vie.
=== INTENTION 2 ===
Part de : rien
Changements : un tronc commun récrit.
Attendu : moins de coupures.
=== FIN ===
"""


def test_the_intentions_follow_their_pattern_and_name_known_candidates():
    assert re.fullmatch(intentions_pattern(2), INTENTIONS)
    assert not re.fullmatch(intentions_pattern(3), INTENTIONS)
    first, second = parse_intentions(INTENTIONS, 2, ["g00-defaut", "g01-02"])
    assert first == Intention(("g01-02", "g00-defaut"), "profil de Yoko plus bavard.",
                              "plus de vie.")
    assert second.bases == ()
    assert second.text() == ("Part de : rien (une idée neuve). Changements : un tronc commun "
                             "récrit. Attendu : moins de coupures.")
    assert Intention.from_json(first.to_json()) == first
    with pytest.raises(ValueError, match="inconnus"):
        parse_intentions(INTENTIONS, 2, ["g00-defaut"])
    with pytest.raises(ValueError, match="1 à 3"):
        parse_intentions(INTENTIONS, 3, ["g00-defaut", "g01-02"])
    both = INTENTIONS.replace("g01-02, g00-defaut", "« g01-02 » et g00-defaut.")
    assert parse_intentions(both, 2, ["g00-defaut", "g01-02"])[0].bases == ("g01-02",
                                                                             "g00-defaut")


def test_each_candidate_request_shares_the_context_and_lists_every_intention():
    context = context_text("- un point", [Shown(seed(), evaluation(4), 1)], 3, 150)
    planned = parse_intentions(INTENTIONS, 2, ["g00-defaut", "g01-02"])
    asked = intentions_text(context, 2)
    request = candidate_request(context, "g02-02", 2, planned)
    assert asked.startswith(context) and request.startswith(context)
    assert "décide des 2 candidats" in asked
    assert "exposants de 0.001 à 1, unites_prefill de 4 à 30" in asked
    assert "1. Part de : g01-02, g00-defaut." in request
    assert "2. Part de : rien" in request
    assert "Écris le candidat g02-02, nouveau et complet, qui réalise l'intention 2" in request
    # une idée neuve garde les réglages du mieux classé (essai9, g02-04 : des
    # exposants recopiés à 1 rendaient la table injouable)
    assert "reprends ceux du candidat le mieux classé" in request
    # le repli, un à un, garde le même début
    assert user_text("g02-01", "- un point", [Shown(seed(), evaluation(4), 1)], 3, [],
                     150).startswith(context)


def test_faulty_intentions_are_asked_again_with_the_error():
    answers = iter(["Voici mes idées.", INTENTIONS.replace("rien", "g09-09")])
    asked = []

    def ask(system, user):
        asked.append(user)
        return next(answers, INTENTIONS)
    planned, errors = plan(ask, "t", "u", 2, ["g00-defaut", "g01-02"])
    assert len(planned) == 2 and len(asked) == 3
    assert "1 à 2" in errors[0] and "inconnus" in errors[1]
    assert asked[2].startswith("u\n\n(Ta réponse précédente a été refusée : intention 2")
    planned, errors = plan(lambda s, u: "non", "t", "u", 2, [])
    assert planned is None and len(errors) == 3


def test_the_intention_comes_last_once_the_candidate_is_written():
    text = candidate_text(seed())
    assert text.index("=== PROFIL WALTER ===") < text.index("=== INTENTION ===") < text.index(
        "=== FIN ===")
    assert re.fullmatch(answer_pattern(), text + "\n")
    cut = text[:text.index("=== INTENTION ===")]  # coupée avant la fin
    with pytest.raises(ValueError, match="inachevée"):
        parse(cut, "c", [], 1)


# --- les réglages que le cadre fixe, que le générateur ne voit pas ---

FIXED = {"question": {"forme": "question"},
         "tirage": {"temperature": 1.0, "top_k": 64, "top_p": 0.95},
         "generation": {"tokens_par_segment": 16, "tokens_par_pensee": 16}}


def test_the_generator_sees_only_the_settings_it_is_asked_about():
    """Benjamin, 2 décembre : le générateur ne voit que les réglages sur
    lesquels on lui demande son avis."""
    task = task_text([GameSpec(SCENARIOS / "train-de-minuit.md", ("Yoko",))], 150, 1, FIXED)
    for gone in ("[tirage]", "temperature", "top_k", "[generation]", "tokens_par_segment",
                 "forme =", "liste_etat", "deux formes"):
        assert gone not in task, gone
    assert "unites_prefill = 12" in task and "[question]" in task
    assert "Le TOML des sections [question], [libelles], [exposants]." in task
    assert "La question `<agir>` : le transcript est clos par une balise" in task
    full = task_text([GameSpec(SCENARIOS / "train-de-minuit.md", ("Yoko",))], 150, 1)
    assert "[tirage]" in full and "deux formes" in full


def test_a_candidate_is_written_without_the_fixed_settings_and_gets_them_back():
    seed_ = seed()
    seed_.settings["question"]["forme"] = "question"
    shown = Candidate(seed_.name, seed_.intention, seed_.consignes, seed_.profils,
                      visible_settings(seed_.settings, FIXED), [], 0)
    text = candidate_text(shown)
    settings_part = text.split("=== TRONC COMMUN ===")[0]
    assert "[tirage]" not in settings_part and "forme =" not in settings_part
    pattern = answer_pattern(FIXED)
    assert re.fullmatch(pattern, text + "\n")
    assert not re.fullmatch(pattern, candidate_text(seed_) + "\n")  # [tirage] refusé
    again = parse(text, "g01-01", [], 1, fixed=FIXED)
    assert again.settings["tirage"] == FIXED["tirage"]
    assert again.settings["question"] == {"forme": "question",
                                          "unites_prefill": seed_.settings["question"][
                                              "unites_prefill"]}
    assert list(again.settings) == ["question", "libelles", "exposants", "tirage",
                                    "generation"]
    with pytest.raises(ValueError, match="sections"):
        parse(candidate_text(seed_), "g01-01", [], 1, fixed=FIXED)
    assert "temperature" not in bounds_text(FIXED) and "unites_prefill" in bounds_text(FIXED)
