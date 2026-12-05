"""Les mesures calculées sur la vue d'ensemble d'une partie, pour le juge
(conception 9.3, exps/juge/)."""

from jidar.optimisation.mesures import measure, measures_text

OVERVIEW = """[MJ Vera parle] Un corbeau se pose. Yoko, que fait Nissa ?
[Silence 0,3 s]
    [0,1 s -> 0,3 s : Yoko pense] Il veut me
[MJ Vera parle] Le corbeau attend. Yoko ?
[Silence 0,2 s]
[MJ Vera parle] Yoko, la parole est à toi : que fait Nissa ?
[Silence 12,0 s]
    [Xéna lève la main]
[Yoko parle] Elle lui parle [Xéna coupe la parole]
[Xéna parle] On fonce ! Je [Xéna baisse la main] dégaine.
[MJ Vera parle] Le pont tremble sous vos pas, et le bruit de l [MJ Vera s'interrompt]
[MJ Vera parle] l'eau gronde."""


def test_the_measures_count_who_speaks_even_a_silent_player():
    found = measure(OVERVIEW, ["Yoko", "Zorro", "Xéna"])
    assert list(found.speakers) == ["Vera", "Yoko", "Zorro", "Xéna"]
    vera, yoko, zorro, xena = found.speakers.values()
    assert (vera.interventions, yoko.interventions, zorro.interventions) == (5, 1, 0)
    assert xena.words == [4]  # sans le geste inséré ni le « ! » isolé
    assert yoko.words == [3]
    # deux relances après « que fait Nissa ? » et « Yoko ? », restées sans réponse
    assert found.unanswered == 2
    assert found.silences == [0.3, 0.2, 12.0]
    assert found.self_cuts == {"Vera": 1} and found.cuts == {"Xéna": 1} and found.hands == 2


def test_the_measures_as_the_judge_reads_them():
    text = measures_text(OVERVIEW, ["Yoko", "Zorro", "Xéna"])
    assert "Zorro 0 % (aucune intervention)" in text
    assert "Vera 83 % (5 interventions, 7 mots en moyenne, 11 au plus)" in text
    assert "Yoko 7 % (1 intervention)" in text
    assert "question restée sans réponse d'un joueur : 2." in text
    assert "Silences : 3, médiane 0,3 s ; 2 de moins d'une demi-seconde, 1 de 10 s ou plus." in text
    assert "Coupures de parole : Xéna 1 ; interruptions de soi-même : Vera 1 ; gestes de la " \
        "main : 2." in text
    assert "Silences : aucun." in measures_text("[MJ Vera parle] Bonjour.", [])
