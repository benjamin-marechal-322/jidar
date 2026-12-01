"""Les candidats de l'optimisation : écrits dans un dossier, relus, chargés
comme des réglages de jeu (conception 9)."""

import pytest

from jidar.optimisation.candidat import (
    CONSIGNES_SECTIONS,
    PROFILE_NAMES,
    Candidate,
    check,
)
from jidar.participants.llm import DATA_DIR
from jidar.participants.llm.sheet import sections

GEMMA = DATA_DIR / "modeles" / "gemma-4-26b-a4b.toml"
DEFAULT = DATA_DIR / "reglages" / "defaut.toml"


def seed():
    return Candidate.from_settings("defaut", "Les réglages par défaut.", DEFAULT)


def test_a_seed_takes_the_texts_and_settings_of_a_settings_file():
    candidate = seed()
    assert list(candidate.consignes) == list(CONSIGNES_SECTIONS)
    assert list(candidate.profils) == list(PROFILE_NAMES)
    assert candidate.consignes["Section MJ"] == sections(
        DATA_DIR / "consignes" / "v2.md")["Section MJ"]
    assert "textes" not in candidate.settings
    assert candidate.settings["tirage"]["top_k"] == 64


def test_a_candidate_written_loads_as_settings_and_reads_back(tmp_path):
    candidate = seed()
    candidate.consignes["Section joueur"] += "\n\n## Un titre de trop\n\n---\n\nEt la suite."
    candidate.write(tmp_path / "c")
    sheet = check(tmp_path / "c", GEMMA)
    assert "Un titre de trop" in sheet.system_text(game_master=False)
    again = Candidate.read(tmp_path / "c")
    assert list(again.consignes) == list(CONSIGNES_SECTIONS)  # le titre n'a pas fait section
    assert "### Un titre de trop" in again.consignes["Section joueur"]
    assert "---" not in again.consignes["Section joueur"]
    assert again.settings == candidate.settings
    assert (again.name, again.intention) == ("defaut", "Les réglages par défaut.")


def test_a_candidate_without_a_profile_or_with_an_empty_section_is_refused(tmp_path):
    candidate = seed()
    del candidate.profils["Zorro"]
    candidate.write(tmp_path / "a")
    with pytest.raises(ValueError, match="Zorro"):
        check(tmp_path / "a", GEMMA)
    candidate = seed()
    candidate.consignes["Section MJ"] = "  "
    candidate.write(tmp_path / "b")
    with pytest.raises(ValueError, match="Section MJ"):
        check(tmp_path / "b", GEMMA)


def test_out_of_range_settings_are_refused_by_the_sheet(tmp_path):
    candidate = seed()
    candidate.settings["exposants"]["penser"] = 1.5
    candidate.write(tmp_path / "c")
    with pytest.raises(ValueError, match="exposant"):
        check(tmp_path / "c", GEMMA)


def test_a_candidate_of_before_the_hand_labels_while_speaking_reads_them_completed(tmp_path):
    """Un candidat d'avant (essai7) : ses gestes de la main quand il a la parole
    prennent le libellé du même geste, et il se montre au générateur complet."""
    candidate = seed()
    candidate.write(tmp_path / "c")
    path = tmp_path / "c" / "reglages.toml"
    text = path.read_text(encoding="utf-8")
    path.write_text("\n".join(line for line in text.splitlines()
                              if not line.startswith(("lever_main_parle", "baisser_main_parle"))),
                    encoding="utf-8")
    again = Candidate.read(tmp_path / "c")
    labels = again.settings["libelles"]
    assert labels["lever_main_parle"] == labels["lever_main"] == "Lever la main"
    assert list(labels).index("lever_main_parle") == list(labels).index("baisser_main") + 1
