"""Le juge et le classement des candidats (conception 9)."""

import json

import pytest

from jidar.optimisation.criteres import KEYS
from jidar.optimisation.juge import judge, parse, system_text, user_text
from jidar.optimisation.selection import (
    axis_scores,
    criterion_means,
    dominates,
    fronts,
    ranking,
)


def verdict_json(score=3, overall=3, **special):
    criteria = {key: {"note": special.get(key, score), "pourquoi": "parce que"} for key in KEYS}
    return json.dumps({"rapport": "Un rapport.", "criteres": criteria, "impression": overall})


def test_the_judge_knows_the_criteria_and_the_game():
    assert all(key in system_text() for key in KEYS)
    text = user_text("Le scénario.", "[Yoko parle] Bonjour.", 63.0, 120.0, stopped=True)
    assert "arrêtée à 63 s" in text and "Le scénario." in text and "Zorro" in text
    two = user_text("S.", "[Yoko parle] Bonjour.", 10.0, 120.0, False, ("Yoko",))
    assert "- Vera :" in two and "- Yoko :" in two and "Zorro" not in two
    assert "Un seul joueur à cette table, Yoko : le critère joueurs_ensemble est non " \
        "évaluable" in two
    assert "Un seul joueur" not in user_text("S.", "o", 1.0, 1.0, False, ("Yoko", "Zorro"))



def test_the_judge_knows_the_game_is_cut_at_a_fixed_time_and_not_to_count_it():
    assert "Cette coupure n'est pas un défaut de la table : ne la compte pas" in system_text()
    # une échelle calibrée : le juge saturait à 5 (essai7, 1er décembre)
    assert "- 4 — bonne : ça marche, avec au moins un défaut visible ;" in system_text()
    assert "interdit le 5 au critère qu'il touche" in system_text()
    text = user_text("S.", "[Yoko parle] Bonjour.", 150.0, 150.0, False)
    assert "Les 150 premières secondes de jeu de la partie, coupées là" in text


def test_a_verdict_is_read_with_its_unjudged_criteria():
    verdict = parse("Voici : " + verdict_json(4, pensees=None) + " fin")
    assert verdict.scores["fluidite"] == 4 and verdict.scores["pensees"] is None
    assert (verdict.report, verdict.overall, verdict.error) == ("Un rapport.", 3, "")


@pytest.mark.parametrize("answer, message", [
    ("pas de JSON", "pas d'objet"),
    ('{"criteres": {}}', "absents"),
    (verdict_json(6), "hors de 1 à 5"),
    (verdict_json(True), "hors de 1 à 5"),
    (verdict_json(3, None), "impression d'ensemble absente"),
])
def test_an_unreadable_verdict_is_refused(answer, message):
    with pytest.raises(ValueError, match=message):
        parse(answer)


def test_the_judge_asks_again_then_gives_up_with_the_error():
    asked = []

    def ask(system, user):
        asked.append(user)
        return "rien" if len(asked) == 1 else verdict_json(2)
    assert judge(ask, "s", "o", 10, 10, False).scores["rythme"] == 2
    assert "illisible" in asked[1]
    verdict = judge(lambda s, u: "rien", "s", "o", 10, 10, False)
    assert verdict.error and not verdict.scores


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


def test_two_slips_of_gemma_are_accepted():
    """L'impression rangée parmi les critères, et l'accolade des critères
    oubliée à la fin (essai6)."""
    data = json.loads(verdict_json(4, None))
    del data["impression"]
    data["criteres"]["impression"] = 2
    inside = json.dumps(data)
    assert parse(inside).overall == 2
    assert parse(inside[:-1]).overall == 2  # l'accolade finale des critères manque
