"""Fiche du modèle, réglages de jeu et textes des prompts (conception 7.5)."""

import dataclasses
import re

import pytest

from jidar.participants.llm.actions import EXPONENT_KEYS, LABEL_KEYS, QUESTION_LABELS
from jidar.participants.llm.sheet import (
    DATA_DIR,
    DEFAULT_SETTINGS,
    NOTES_TITLE,
    ModelSheet,
    game_master_profile,
    sections,
)

GEMMA = DATA_DIR / "modeles" / "gemma-4-26b-a4b.toml"


def test_the_repository_sheet_settings_and_texts_load():
    sheet = ModelSheet.load(GEMMA)
    assert sheet.consignes.exists() and sheet.profiles == DATA_DIR / "profils.md"
    player, game_master = sheet.system_text(False), sheet.system_text(True)
    assert "Ton participant est un joueur." in player
    assert "Ton participant est le maître du jeu" in game_master
    assert "Ton participant est un joueur." not in game_master
    assert {"Yoko", "Zorro", "Vera", "Xéna", "Walter"} <= set(sections(sheet.profiles))
    assert sheet.end_token is None  # déduit du gabarit
    assert sheet.reply_suffix is None  # le prompt de génération, tel quel
    assert set(sheet.labels) == set(LABEL_KEYS) and set(sheet.exponents) == set(EXPONENT_KEYS)
    assert (sheet.segment_tokens, sheet.thought_tokens, sheet.reserve_factor) == (16, 16, 8)


@pytest.mark.parametrize("name", ["defaut", "essai-c15", "variante-ben01"])
def test_every_settings_file_of_the_repository_loads(name):
    sheet = ModelSheet.load(GEMMA, DATA_DIR / "reglages" / f"{name}.toml")
    assert sheet.profiles.exists()


def test_the_settings_of_the_trial_ask_a_question_with_small_exponents():
    sheet = ModelSheet.load(GEMMA, DATA_DIR / "reglages" / "essai-c15.toml")
    assert sheet.agir_form == "question"
    assert (sheet.exponents["parole_coupe"], sheet.exponents["interrompre"]) == (0.01, 0.03)
    assert {k for k, v in sheet.exponents.items() if v == 0.1} == set(sheet.exponents) - {
        "parole_coupe", "interrompre"}
    assert sheet.labels["rien_ecoute"] == QUESTION_LABELS["rien_ecoute"]


def test_every_model_sheet_of_the_repository_loads():
    for path in sorted((DATA_DIR / "modeles").glob("*.toml")):
        ModelSheet.load(path)


def test_the_muse_glimmer_sheet_declares_the_reply_suffix():
    sheet = ModelSheet.load(DATA_DIR / "modeles" / "muse-glimmer-30b.toml")
    assert sheet.reply_suffix == " to=user<|message|>"
    assert sheet.template_options == {}
    assert sheet.newline == "fin"
    gemma = ModelSheet.load(GEMMA)
    assert gemma.newline == "debut"
    # la même contrainte, le saut de ligne en plus
    assert sheet.constraint == gemma.constraint.replace("]*", "\\n]*")
    assert re.fullmatch(sheet.constraint, "Bon.\nSuite")
    assert not re.fullmatch(gemma.constraint, "Bon.\nSuite")


def test_the_game_settings_are_given_back_complete():
    sheet = ModelSheet.load(GEMMA)
    settings = sheet.game_settings()
    assert set(settings) == {"textes", "question", "libelles", "exposants", "tirage",
                             "generation"}
    assert settings["tirage"] == {"temperature": 1.0, "top_k": 64, "top_p": 1.0}
    assert settings["textes"]["profils"] == str(DATA_DIR / "profils.md")


def test_the_game_master_profile_carries_the_scenario(tmp_path):
    profiles = tmp_path / "profils.md"
    profiles.write_text("Profils\n\n---\n\n## Vera\n\nVera mène\nla partie.\n", encoding="utf-8")
    scenario = tmp_path / "scenario.md"
    scenario.write_text("En-tête\n\n---\n\nUne auberge,\nla nuit.\n", encoding="utf-8")
    assert game_master_profile("Vera", scenario, profiles) == (
        f"Vera mène la partie.\n\n{NOTES_TITLE}\n\nUne auberge, la nuit."
    )


def test_unwrap_keeps_fenced_blocks_as_they_are():
    from jidar.participants.llm.sheet import unwrap
    text = ("Un exemple,\ncommenté :\n\n```\n[Alice parle] Bonjour.\n→ Bien.\n```\n\n"
            "La suite\nrecollée.")
    assert unwrap(text) == (
        "Un exemple, commenté :\n\n```\n[Alice parle] Bonjour.\n→ Bien.\n```\n\n"
        "La suite recollée."
    )


def written(tmp_path, source, old, new, name):
    """Un fichier du dépôt, une ligne remplacée, écrit à côté ; les chemins
    des réglages restent ceux du dépôt."""
    text = source.read_text(encoding="utf-8")
    assert old in text, old
    # les antislashes d'un chemin Windows seraient des échappements en chaîne TOML
    text = text.replace(old, new).replace('"../', f'"{DATA_DIR.as_posix()}/')
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.parametrize("old, new, message", [
    ('nom = "nvidia', 'name = "nvidia', "clé inconnue"),
    ('nom = "nvidia/Gemma-4-26B-A4B-NVFP4"', 'nom = ""', "sans nom"),
    ("[generation]", "[generations]", "section inconnue"),
    ("contrainte = ", "contrainte = \"\"\ncontraint = ", "clé inconnue"),
    ("gabarit = {", 'saut_de_ligne = "milieu"\ngabarit = {', "saut de ligne"),
])
def test_a_wrong_model_sheet_is_refused_with_its_name(tmp_path, old, new, message):
    path = written(tmp_path, GEMMA, old, new, "fiche.toml")
    with pytest.raises(ValueError, match=message) as caught:
        ModelSheet.load(path)
    assert f"fiche {path}" in str(caught.value)


@pytest.mark.parametrize("old, new, message", [
    ("temperature = 1.0", "temperatur = 0.3", "clé inconnue : \\[tirage\\] temperatur"),
    ("[exposants]", "[exposant]", "section inconnue"),
    ('penser = "', 'pensr = "', "clé inconnue : \\[libelles\\] pensr"),
    ("top_k = 64", 'top_k = "64"', "valeur invalide"),
    ("lever_main = 1.0", "lever_main = 1.5", "exposant hors de"),
    ("lever_main = 1.0", "lever_main = 0", "exposant hors de"),
    ("lever_main = 1.0", "lever_main = nan", "non finie"),
    ("lever_main = 1.0\n", "", "obligatoire absente : \\[exposants\\] lever_main"),
    ('rien_ecoute = "Ne rien faire"\n', "", "obligatoire absente : \\[libelles\\] rien_ecoute"),
    ('consignes = "../consignes/v2.md"\n', "", "obligatoire absente : \\[textes\\] consignes"),
    ("tokens_par_segment = 16", "tokens_par_segment = 0", "tokens par segment"),
    ("tokens_par_pensee = 16", "tokens_par_pensee = 0", "tokens par pensée"),
    ("unites_prefill = 12", "unites_prefill = 0", "pré-remplissage"),
    ('forme = "liste_etat"', 'forme = "liste"', "forme"),
    ("temperature = 1.0", "temperature = -0.5", "température"),
    ("temperature = 1.0", "temperature = inf", "non finie"),
    ("top_p = 1.0", "top_p = 1.5", "top-p"),
    ('sections_joueur = ["Tronc commun", "Section joueur"]',
     'sections_joueur = ["Tronc commun", 3]', "des noms attendus"),
    ('sections_joueur = ["Tronc commun", "Section joueur"]',
     'sections_joueur = ["Inconnue"]', "sections absentes de v2.md"),
    ('consignes = "../consignes/v2.md"', 'consignes = "../consignes/absentes.md"', "illisibles"),
    ('profils = "../profils.md"', 'profils = "../absents.md"', "profils illisibles"),
    ('penser = "Réfléchir longuement en silence, sans parler pendant plusieurs secondes"',
     'penser = ""', "libellé d'action vide"),
])
def test_wrong_settings_are_refused_with_their_name(tmp_path, old, new, message):
    path = written(tmp_path, DEFAULT_SETTINGS, old, new, "reglages.toml")
    with pytest.raises(ValueError, match=message) as caught:
        ModelSheet.load(GEMMA, path)
    assert f"réglages {path}" in str(caught.value)


def test_settings_without_the_hand_labels_while_speaking_play_as_before(tmp_path):
    """Des réglages d'avant les gestes de la main quand on a la parole : ces
    libellés prennent celui du même geste."""
    path = written(tmp_path, DEFAULT_SETTINGS,
                   'lever_main_parle = "Lever la main (tu as déjà la parole)"\n', "",
                   "reglages.toml")
    sheet = ModelSheet.load(GEMMA, path)
    assert sheet.labels["lever_main_parle"] == sheet.labels["lever_main"] == "Lever la main"
    assert sheet.labels["baisser_main_parle"] == "Baisser la main (tu gardes la parole)"
    assert list(sheet.labels) == list(LABEL_KEYS)


def test_the_settings_paths_are_relative_to_their_file(tmp_path):
    (tmp_path / "textes").mkdir()
    for name in ("v2.md", "profils.md"):
        source = DATA_DIR / ("consignes/v2.md" if name == "v2.md" else "profils.md")
        (tmp_path / "textes" / name).write_text(source.read_text(encoding="utf-8"),
                                                encoding="utf-8")
    text = DEFAULT_SETTINGS.read_text(encoding="utf-8")
    text = text.replace("../consignes/v2.md", "textes/v2.md").replace("../profils.md",
                                                                       "textes/profils.md")
    (tmp_path / "reglages.toml").write_text(text, encoding="utf-8")
    sheet = ModelSheet.load(GEMMA, tmp_path / "reglages.toml")
    assert sheet.consignes == tmp_path / "textes" / "v2.md"


def test_a_replaced_value_is_checked_too():
    sheet = ModelSheet.load(GEMMA)
    with pytest.raises(ValueError, match="exposant"):
        dataclasses.replace(sheet, exponents=sheet.exponents | {"lever_main": 2.0})
    with pytest.raises(ValueError, match="exposants : il faut"):
        dataclasses.replace(sheet, exponents={"lever_main": 1.0})
    with pytest.raises(ValueError, match="libellés : il faut"):
        dataclasses.replace(sheet, labels={"penser": "Penser"})


def test_an_empty_constraint_or_end_token_is_refused():
    sheet = ModelSheet.load(GEMMA)
    with pytest.raises(ValueError, match="contrainte"):
        dataclasses.replace(sheet, constraint="")
    with pytest.raises(ValueError, match="fin de tour"):
        dataclasses.replace(sheet, end_token="")
    with pytest.raises(ValueError, match="suite d'ouverture"):
        dataclasses.replace(sheet, reply_suffix="")


def test_without_labels_or_exponents_the_code_defaults_are_those_of_the_form():
    sheet = ModelSheet.load(GEMMA)
    built = ModelSheet(model="m", template_options={}, consignes=sheet.consignes,
                       player_sections=("Tronc commun",), game_master_sections=("Tronc commun",),
                       agir_form="question")
    assert built.labels == QUESTION_LABELS
    assert set(built.exponents.values()) == {1.0}


@pytest.mark.parametrize("old, new, message", [
    ('rien_silence = "Ne rien faire"', 'rien_silence = "   "', "libellé d'action vide"),
    ('rien_silence = "Ne rien faire"', 'rien_silence = "Écouter {autre}"', "{autre} hors"),
])
def test_blank_labels_and_misplaced_other_names_are_refused(tmp_path, old, new, message):
    path = written(tmp_path, DATA_DIR / "reglages" / "defaut.toml", old, new, "r.toml")
    with pytest.raises(ValueError, match=message):
        ModelSheet.load(GEMMA, path)


def test_a_section_ends_before_its_separator_lines_even_doubled(tmp_path):
    path = tmp_path / "textes.md"
    path.write_text("En-tête.\n\n---\n\n## Un\n\nTexte un.\n\n---\n\n---\n\n"
                    "## Deux\n\nTexte deux.\n", encoding="utf-8")
    assert sections(path) == {"Un": "Texte un.", "Deux": "Texte deux."}
