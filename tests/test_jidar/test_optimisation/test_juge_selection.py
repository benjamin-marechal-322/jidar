"""Le juge et le classement des candidats (conception 9)."""

import re
import threading
from dataclasses import replace

import pytest

from jidar.inference import FakeInferenceService, Sampling
from jidar.optimisation.criteres import KEYS
from jidar.optimisation.juge import (
    REPORT_PATTERN,
    SECTIONS,
    Verdict,
    answer_paths,
    judge,
    note_of,
    system_text,
    user_text,
)
from jidar.optimisation.selection import (
    axis_scores,
    criterion_means,
    dominates,
    fronts,
    ranking,
)
from jidar.participants.llm import DATA_DIR, ModelSheet


def judge_answer(text: str) -> str:
    """Une réponse du juge qui suit la contrainte du rapport : `text` dans
    chacun de ses paragraphes, puis l'en-tête des notes."""
    return "".join(f"{section} : {text}\n\n" for section in SECTIONS) + "Notes :\n"


def judged_report(text: str) -> str:
    """Le rapport que garde le verdict d'une réponse `judge_answer(text)`."""
    return judge_answer(text).removesuffix("\n\nNotes :\n")

GEMMA = ModelSheet.load(DATA_DIR / "modeles" / "gemma-4-26b-a4b.toml")


def service(reports, notes):
    """Le double du serveur pour le juge : `reports`, les rapports tirés tour à
    tour ; `notes(fin, candidats)`, les probabilités des réponses."""
    answers = iter(reports)
    return FakeInferenceService(scorer=notes, generator=lambda text: (next(answers), True))


def run(fake, **options):
    return judge(fake, GEMMA, "Le scénario.", "[Yoko parle] Bonjour.", 150.0,
                 sampling=Sampling(0.3), tokens=100, **options)


def test_the_judge_knows_the_criteria_and_the_game():
    assert all(key in system_text() for key in KEYS)
    text = user_text("Le scénario.", "[Yoko parle] Bonjour.", 63.0)
    assert "Les 63 premières secondes de jeu" in text and "Le scénario." in text
    assert "Zorro" in text
    two = user_text("S.", "[Yoko parle] Bonjour.", 10.0, ("Yoko",))
    assert "- Vera :" in two and "- Yoko :" in two and "Zorro" not in two
    assert "Un seul joueur à cette table, Yoko : le critère joueurs_ensemble est non " \
        "évaluable" in two
    assert "Un seul joueur" not in user_text("S.", "o", 1.0, ("Yoko", "Zorro"))



def test_the_judge_knows_the_game_is_cut_at_a_fixed_time_and_not_to_count_it():
    assert "Cette coupure n'est pas un défaut de la table : ne la compte pas" in system_text()
    # une échelle calibrée : le juge saturait à 5 (essai7, 1er décembre)
    assert "- 4 — bonne : ça marche, avec au moins un défaut visible ;" in system_text()
    assert "interdit le 5 au critère qu'il touche" in system_text()
    text = user_text("S.", "[Yoko parle] Bonjour.", 150.0)
    assert "Les 150 premières secondes de jeu de la partie, coupées là" in text


def test_the_judge_sees_only_game_time_not_the_computation():
    """Ni la durée demandée ni l'arrêt faute de temps : du temps de jeu
    seulement (Benjamin, 3 décembre)."""
    text = user_text("S.", "[Yoko parle] Bonjour.", 63.0)
    assert "calcul" not in text and "arrêtée" not in text


def report(*sections: str) -> str:
    """Un rapport dont chaque paragraphe est ouvert par l'intitulé donné."""
    return "".join(f"{section} : ce qui marche, ce qui ne marche pas.\n\n"
                   for section in sections) + "Notes :\n"


def test_the_report_has_a_paragraph_per_axis_then_the_overall_impression():
    """Un rapport complet sans être bavard (Benjamin, 3 décembre) : un
    paragraphe par axe, puis un sur l'impression, chacun ouvert par son
    intitulé, imposé par la contrainte."""
    assert SECTIONS == ("Les tours de parole", "Le MJ", "Les joueurs",
                        "La langue et le contenu", "L'impression d'ensemble")
    assert ("chacun commençant par son intitulé — « Les tours de parole : », « Le MJ : », "
            "« Les joueurs : », « La langue et le contenu : », « L'impression d'ensemble : »"
            ) in " ".join(system_text().split())
    assert re.fullmatch(REPORT_PATTERN, report(*SECTIONS))
    assert not re.fullmatch(REPORT_PATTERN, report(*SECTIONS[:4]))
    assert not re.fullmatch(REPORT_PATTERN, report(*SECTIONS[1:], SECTIONS[0]))
    assert not re.fullmatch(REPORT_PATTERN, "Deux\nlignes.\n\n" + report(*SECTIONS))


def test_the_report_cannot_spend_its_paragraphs_on_titles_or_blank_lines():
    """Laissé libre de ses paragraphes, Qwen écrivait des titres et des
    lignes blanches à leur place (essai10, 3 décembre : 201 rapports sur 240
    avec un seul paragraphe de contenu)."""
    seen = ("**Rapport d'évaluation**\n\n**Les tours de parole**\n\n     \n\n     \n\n"
            "     \n\nNotes :\n")
    assert not re.fullmatch(REPORT_PATTERN, seen)
    empty = report(*SECTIONS).replace("Le MJ : ce qui", "Le MJ :  ce qui")
    assert not re.fullmatch(REPORT_PATTERN, empty)
    assert not re.fullmatch(REPORT_PATTERN, "**Les tours de parole** : bien.\n\n"
                            + report(*SECTIONS[1:]))


def test_each_note_is_the_expected_value_of_its_probabilities():
    """La note : l'espérance sur 1 à 5, sans le hasard d'un tirage (Benjamin,
    1er décembre) ; NA l'emporte : non évaluable ; la masse ailleurs est
    gardée, comme indicateur."""
    def notes(text, candidates):
        by = {c.strip(): c for c in candidates}
        if text.endswith("- pensees :"):
            return {by["NA"]: 0.6, by["4"]: 0.3}
        if text.endswith("- impression :"):
            return {by["NA"]: 0.7, by["5"]: 0.1, by["3"]: 0.1}
        return {by["4"]: 0.5, by["5"]: 0.3, "Oui": 0.2}
    records = []
    verdict = run(service([judge_answer("Un rapport.")], notes), record=records.append)
    assert verdict.report == judged_report("Un rapport.") and not verdict.error
    assert verdict.scores["fluidite"] == pytest.approx((4 * 0.5 + 5 * 0.3) / 0.8)
    assert verdict.scores["pensees"] is None
    assert verdict.overall == pytest.approx(4.0)  # l'impression n'est jamais NA
    assert verdict.probabilities["fluidite"]["autre"] == pytest.approx(0.2)
    assert Verdict.from_json(verdict.to_json()) == verdict
    [text] = records
    assert text.startswith(judge_answer("Un rapport.") + "- fluidite : 4.38")
    assert "- pensees : NA" in text and "- impression : 4.00" in text


def test_the_notes_are_read_in_one_request_after_the_report():
    fake = service([judge_answer("R.")], lambda text, c: {c[2]: 1.0})
    verdict = run(fake)
    after, straight = [call for call in fake.calls if call.kind == "score"]
    assert len(after.texts) == len(KEYS) + 1
    assert all(t.startswith(after.texts[0][: -len("- fluidite :")]) for t in after.texts)
    assert after.texts[-1].endswith(judge_answer("R.") + "- impression :")
    # puis sans rapport, juste après la partie, à titre de mesure
    assert "R.\n" not in straight.texts[-1].split("Bonjour.", 1)[1]
    assert straight.texts[-1].endswith("Notes :\n- impression :")
    assert verdict.direct["impression"] == 3.0 and verdict.direct["fluidite"] == 3.0


def test_several_reports_are_averaged_through_their_probabilities():
    """Trois rapports, en même temps : leurs probabilités sont moyennées, puis
    chaque note en est tirée (conception 9.3)."""
    reports = iter([judge_answer("Bien."), judge_answer("Moyen."), judge_answer("Mal.")])

    def notes(text, candidates):
        by = {c.strip(): c for c in candidates}
        if "Bien." in text:
            return {by["5"]: 1.0}
        if "Mal." in text:
            return {by["NA"]: 1.0} if text.endswith("- pensees :") else {by["2"]: 1.0}
        return {by["4"]: 1.0}
    fake = FakeInferenceService(scorer=notes, generator=lambda text: (next(reports), True))
    verdict = run(fake, reports=3)
    assert verdict.scores["fluidite"] == pytest.approx(11 / 3)
    assert verdict.scores["pensees"] == pytest.approx(4.5)  # NA : un tiers seulement
    expected = [judged_report(t) for t in ("Bien.", "Mal.", "Moyen.")]
    assert sorted([verdict.report, *verdict.reports]) == expected
    assert verdict.probabilities["pensees"]["NA"] == pytest.approx(1 / 3)


def test_an_unreadable_judgement_is_asked_again_then_the_error_is_kept():
    """Des notes sans masse (une question mal comprise) : le juge recommence,
    rapport compris ; après deux essais, le verdict porte l'erreur."""
    calls = []

    def notes(text, candidates):
        calls.append(text)
        return {"Oui": 1.0} if len(calls) <= len(KEYS) + 1 else {candidates[0]: 1.0}
    verdict = run(service([judge_answer("R.")] * 2, notes))
    assert not verdict.error and verdict.overall == 1.0
    nothing = run(service([judge_answer("R.")] * 2, lambda text, c: {"Oui": 1.0}))
    assert nothing.error == "aucune probabilité sur les notes" and not nothing.scores


class CutDigits(FakeInferenceService):
    """Un tokeniseur à la manière de Qwen : l'espace devant un chiffre est un
    token à part, celle devant des lettres leur est collée."""

    def tokenize(self, text):
        return [self._id(piece) for piece in re.findall(r"\s(?=\d)|\d|\s*[^\s\d]+|\s+", text)]


def test_an_answer_in_several_tokens_is_read_token_after_token():
    """« 4 » s'écrit « » puis « 4 », « NA » d'un seul token : la probabilité
    d'une note est celle de l'espace, puis du chiffre après elle, lues dans
    la même requête (Qwen, 1er décembre)."""
    def notes(text, candidates):
        if text.endswith(": "):
            return {"4": 0.5, "5": 0.5}
        return {" ": 0.7, " NA": 0.3}
    answers = iter([judge_answer("R.")])
    fake = CutDigits(scorer=notes, generator=lambda text: (next(answers), True))
    paths = answer_paths(fake)
    assert [[fake.token_text(t) for t in p] for p in paths] == [
        [" ", "1"], [" ", "2"], [" ", "3"], [" ", "4"], [" ", "5"], [" NA"]]
    verdict = run(fake)
    assert verdict.scores["fluidite"] == pytest.approx(4.5)
    assert verdict.probabilities["fluidite"]["NA"] == pytest.approx(0.3)
    assert verdict.probabilities["fluidite"]["4"] == pytest.approx(0.35)
    scored = [call for call in fake.calls if call.kind == "score"][0]
    assert len(scored.texts) == 2 * (len(KEYS) + 1)  # deux débuts de réponse par note


def test_the_answers_and_the_notes():
    fake = FakeInferenceService()
    assert [[fake.token_text(t) for t in p] for p in answer_paths(fake)] == [
        [" 1"], [" 2"], [" 3"], [" 4"], [" 5"], [" NA"]]
    assert note_of({"3": 1.0}) == 3 and note_of({"NA": 0.5, "2": 0.4}) is None
    with pytest.raises(ValueError):
        note_of({"NA": 0.2}, overall=True)
    assert "- impression : …" in system_text() and "NA si la partie" in system_text()


def test_means_ignore_unjudged_criteria_and_axes_average_theirs():
    rows = [dict.fromkeys(KEYS, 2) | {"pensees": None}, dict.fromkeys(KEYS, 4)]
    means = criterion_means(rows)
    assert means["fluidite"] == 3 and means["pensees"] == 4
    assert axis_scores(means)["langue"] == pytest.approx(10 / 3)
    assert criterion_means([])["fluidite"] is None


def test_pareto_fronts_keep_candidates_better_each_on_an_axis():
    a = {"tours": 4, "mj": 2, "joueurs": 3, "langue": 3}
    b = {"tours": 2, "mj": 4, "joueurs": 3, "langue": 3}
    c = {"tours": 2, "mj": 2, "joueurs": 3, "langue": 3}
    d = {"tours": None, "mj": 2, "joueurs": 3, "langue": 3}
    assert dominates(a, c) and not dominates(a, b) and not dominates(c, c)
    assert dominates(c, d)  # un axe non jugé compte pour 1
    assert fronts({"a": a, "b": b, "c": c, "d": d}) == [["a", "b"], ["c"], ["d"]]



def test_the_ranking_follows_the_overall_impression_then_the_axes_then_the_fronts():
    """L'impression d'ensemble d'abord : un candidat chanceux sur un seul axe
    (premier front) ne passe pas devant un meilleur (Benjamin, 1er décembre)."""
    lucky = {"tours": 3.2, "mj": 4.6, "joueurs": 4.2, "langue": 4.5}
    good = {"tours": 4.1, "mj": 4.7, "joueurs": 3.9, "langue": 4.8}
    weak = {"tours": 3.0, "mj": 4.5, "joueurs": 3.9, "langue": 4.4}
    scores = {"lucky": lucky, "good": good, "weak": weak}
    assert fronts(scores) == [["good", "lucky"], ["weak"]]
    assert ranking(scores, {"lucky": 3.5, "good": 4.4, "weak": 4.4}) == ["good", "weak", "lucky"]
    # même impression, même moyenne des axes jugés : le front départage (un
    # axe non jugé compte pour 1 dans la domination, pas dans la moyenne)
    full = {"tours": 4.0, "mj": 4.0, "joueurs": 4.0, "langue": 4.0}
    partial = {"tours": None, "mj": 4.0, "joueurs": 4.0, "langue": 4.0}
    assert ranking({"a": partial, "b": full}, {"a": 4, "b": 4}) == ["b", "a"]


def test_a_failed_report_is_left_aside_and_the_others_count():
    """Un des trois rapports échoue deux fois : les deux autres font la note."""
    lock, calls = threading.Lock(), []

    def report(text):  # deux rapports lisibles, puis plus que des illisibles
        with lock:
            calls.append(text)
            return judge_answer("Bien." if len(calls) <= 2 else "Rien."), True

    def notes(text, candidates):
        if "Rien." in text:
            return {"Oui": 1.0}
        return {next(c for c in candidates if c.strip() == "4"): 1.0}
    fake = FakeInferenceService(scorer=notes, generator=report)
    verdict = run(fake, reports=3)
    assert not verdict.error and verdict.overall == 4.0 and len(verdict.reports) == 1
    assert len(calls) == 4  # le troisième rapport, essayé deux fois


def thinking_service(thought="Yoko ne parle presque pas.</think>\n\n"):
    """Le double du serveur avec un gabarit sans raisonnement (le bloc de
    pensée vide de Qwen) : la réflexion, puis le rapport."""
    from jidar.inference.fake import FAKE_SKELETON

    skeleton = replace(FAKE_SKELETON, user_to_assistant="\n</utilisateur><reponse>\n"
                                                        "<think>\n\n</think>\n\n")

    def generator(text):
        return (thought if text.endswith("<think>\n") else judge_answer("R.")), True

    return FakeInferenceService(scorer=lambda text, c: {c[2]: 1.0}, generator=generator,
                                skeleton=skeleton)


def test_the_judge_can_think_before_each_report():
    """Avec `thinking`, comme le gabarit de Qwen quand il raisonne : le bloc
    de pensée vide est rouvert ; la réflexion, tirée à part, précède le
    rapport contraint ; elle est enregistrée, pas gardée dans le verdict, et
    les notes sont lues après le rapport (Benjamin, 4 décembre)."""
    from jidar.optimisation.juge import THINKING_SAMPLING

    fake = thinking_service()
    records = []
    verdict = run(fake, record=records.append, thinking=500)
    think, report = [call for call in fake.calls if call.kind == "generate"]
    assert think.texts[0].endswith("<reponse>\n<think>\n") and think.max_tokens == 500
    assert report.texts[0].endswith("<think>\nYoko ne parle presque pas.</think>\n\n")
    assert verdict.report == judged_report("R.") and not verdict.error
    assert records[0].startswith("<think>\nYoko ne parle presque pas.</think>\n\n"
                                 + judge_answer("R."))
    after, straight = [call for call in fake.calls if call.kind == "score"]
    # les notes, lues après la réflexion et le rapport
    assert after.texts[0].endswith("Yoko ne parle presque pas.</think>\n\n"
                                   + judge_answer("R.") + "- fluidite :")
    # sans rapport : sans réflexion, sur le bloc de pensée vide
    assert straight.texts[0].endswith("<think>\n\n</think>\n\nNotes :\n- fluidite :")
    assert THINKING_SAMPLING.temperature == 1.0 and THINKING_SAMPLING.top_k == 20


def test_the_level_of_thinking_is_qwens_instruction_in_the_system_message():
    """Les niveaux de Qwen3.8 (`reasoning_effort`) : la consigne que son
    gabarit met en tête du message système ; aucune pour `medium`."""
    fake = thinking_service()
    run(fake, thinking=500, effort="xhigh")
    think = next(call for call in fake.calls if call.kind == "generate")
    assert "<systeme>\nReasoning effort is set to xhigh. Please think carefully" in (
        think.texts[0])
    straight = [call for call in fake.calls if call.kind == "score"][-1]
    assert "Reasoning effort" not in straight.texts[0]
    fake = thinking_service()
    run(fake, thinking=500)
    assert "Reasoning effort" not in next(
        call for call in fake.calls if call.kind == "generate").texts[0]
    with pytest.raises(ValueError, match="niveau de réflexion inconnu"):
        run(thinking_service(), thinking=500, effort="max")


def test_a_thought_that_reaches_its_ceiling_is_closed():
    fake = thinking_service("Un deux trois quatre cinq six sept huit.</think>\n\n")
    records = []
    verdict = run(fake, record=records.append, thinking=3)
    report = [call for call in fake.calls if call.kind == "generate"][1]
    assert report.texts[0].endswith("\n</think>\n\n") and not verdict.error
    assert "huit" not in records[0] and verdict.report == judged_report("R.")


def test_thinking_needs_an_empty_thinking_block_to_reopen():
    fake = FakeInferenceService(scorer=lambda text, c: {c[2]: 1.0},
                                generator=lambda text: (judge_answer("R."), True))
    with pytest.raises(ValueError, match="bloc de pensée vide"):
        run(fake, thinking=500)


def test_a_variant_rewrites_criteria_adds_checks_and_reads_measures():
    """Une variante du juge (exps/juge/) : des critères récrits, des points à
    vérifier, des mesures dans le message ; sans elle, le juge est inchangé."""
    plain = system_text()
    variant = system_text({"mj_mene": "Le MJ pose la situation."}, "Points à vérifier : X.")
    assert "- mj_mene — Le MJ pose la situation." in variant
    assert "- mj_mene — Le MJ mène" in plain and "Points à vérifier" not in plain
    assert variant.index("Points à vérifier : X.") > variant.index("- pensees —")
    assert variant.index("Points à vérifier : X.") < variant.index("Et une impression")
    measured = user_text("S.", "[Yoko parle] Bonjour.", 10.0, ("Yoko",), "- Part des mots : …")
    assert "## Mesures, calculées sur le transcript\n\n- Part des mots : …\n\n## La partie" in (
        measured)
    assert "Mesures" not in user_text("S.", "[Yoko parle] Bonjour.", 10.0, ("Yoko",))
    fake = service([judge_answer("R.")], lambda text, c: {c[2]: 1.0})
    run(fake, system="SYSTÈME VARIANTE", measures=True)
    prompt = next(call for call in fake.calls if call.kind == "generate").texts[0]
    assert "SYSTÈME VARIANTE" in prompt and "Tu es un juge expérimenté" not in prompt
    assert "## Mesures, calculées sur le transcript\n\n- Part des mots dits : Vera 0 %" in prompt
