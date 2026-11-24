"""Fiche du modèle et textes des prompts (conception 7.5)."""

import dataclasses
import re

import pytest

from jidar.participants.llm.sheet import (
    DATA_DIR,
    NOTES_TITLE,
    ModelSheet,
    game_master_profile,
    sections,
)


def test_the_repository_sheet_and_texts_load():
    sheet = ModelSheet.load(DATA_DIR / "modeles" / "gemma-4-26b-a4b.toml")
    assert sheet.consignes.exists()
    player, game_master = sheet.system_text(False), sheet.system_text(True)
    assert "Ton participant est un joueur." in player
    assert "Ton participant est le maître du jeu" in game_master
    assert "Ton participant est un joueur." not in game_master
    assert {"Yoko", "Zorro", "Vera", "Xéna", "Walter"} <= set(sections(DATA_DIR / "profils.md"))
    assert sheet.end_token is None  # déduit du gabarit
    assert sheet.reply_suffix is None  # le prompt de génération, tel quel


def test_the_muse_glimmer_sheet_declares_the_reply_suffix():
    sheet = ModelSheet.load(DATA_DIR / "modeles" / "muse-glimmer-30b.toml")
    assert sheet.reply_suffix == " to=user<|message|>"
    assert sheet.template_options == {}
    assert sheet.newline == "fin"
    gemma = ModelSheet.load(DATA_DIR / "modeles" / "gemma-4-26b-a4b.toml")
    assert gemma.newline == "debut"
    # la même contrainte, le saut de ligne en plus
    assert sheet.constraint == gemma.constraint.replace("]*", "\\n]*")
    assert re.fullmatch(sheet.constraint, "Bon.\nSuite")
    assert not re.fullmatch(gemma.constraint, "Bon.\nSuite")


def test_an_unknown_newline_setting_is_refused():
    sheet = ModelSheet.load(DATA_DIR / "modeles" / "gemma-4-26b-a4b.toml")
    with pytest.raises(ValueError, match="saut de ligne"):
        dataclasses.replace(sheet, newline="milieu")


def test_the_sheet_may_declare_the_end_token(tmp_path):
    text = (DATA_DIR / "modeles" / "gemma-4-26b-a4b.toml").read_text(encoding="utf-8")
    text = text.replace("[modele]\n", '[modele]\nfin_de_tour = "<|return|>"\n')
    path = tmp_path / "fiche.toml"
    path.write_text(text, encoding="utf-8")
    assert ModelSheet.load(path).end_token == "<|return|>"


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


def sheet_with(tmp_path, old, new):
    """La fiche du dépôt, une ligne remplacée, écrite à côté."""
    text = (DATA_DIR / "modeles" / "gemma-4-26b-a4b.toml").read_text(encoding="utf-8")
    assert old in text
    path = tmp_path / "fiche.toml"
    path.write_text(text.replace(old, new), encoding="utf-8")
    return path


@pytest.mark.parametrize("old, new, message", [
    ("temperature = 1.0", "temperatur = 0.3", "clé inconnue : \\[tirage\\] temperatur"),
    ("[decision]", "[decisions]", "section inconnue"),
    ('penser = "', 'pensr = "', "clé inconnue : \\[libelles\\] pensr"),
    ("top_k = 64", 'top_k = "64"', "valeur invalide"),
    ('nom = "nvidia', 'name = "nvidia', "clé inconnue"),
    ("exposant = 1.0", "exposant = -1.0", "exposant"),
    ("exposant = 1.0", "exposant = 0", "exposant"),
    ("tokens_par_segment = 16", "tokens_par_segment = 0", "tokens par segment"),
    ("tokens_par_segment = 16", "tokens_par_segment = 3", "tokens par segment < 4"),
    ("tokens_par_segment = 16", "tokens_par_segment = 16\ntokens_par_pensee = 0",
     "tokens par pensée"),
    ("tokens_par_segment = 16", "tokens_par_segment = 16\nfacteur_reserve = 0",
     "facteur de réserve"),
    ("unites_prefill = 12", "unites_prefill = 0", "pré-remplissage"),
    ('forme_agir = "liste_etat"', 'forme_agir = "liste"', "forme"),
    ("temperature = 1.0", "temperature = -0.5", "température"),
    ("temperature = 1.0", "temperature = nan", "non finie"),
    ("temperature = 1.0", "temperature = inf", "non finie"),
    ("exposant = 1.0", "exposant = inf", "non finie"),
    ('sections_joueur = ["Tronc commun", "Section joueur"]',
     'sections_joueur = ["Tronc commun", 3]', "des noms attendus"),
    ('sections_joueur = ["Tronc commun", "Section joueur"]',
     'sections_joueur = ["Inconnue"]', "sections absentes de v2.md"),
    ('consignes = "consignes/v2.md"', 'consignes = "consignes/absentes.md"', "illisibles"),
    ('sections_joueur = ["Tronc commun", "Section joueur"]', "sections_joueur = []",
     "sections de consignes vide"),
    ('nom = "nvidia/Gemma-4-26B-A4B-NVFP4"', 'nom = ""', "sans nom"),
    ('penser = "Réfléchir longuement en silence, sans parler pendant plusieurs secondes"',
     'penser = ""', "libellé d'action vide"),
])
def test_a_wrong_sheet_is_refused_with_its_name(tmp_path, old, new, message):
    path = sheet_with(tmp_path, old, new)
    with pytest.raises(ValueError, match=message) as caught:
        ModelSheet.load(path)
    assert str(path) in str(caught.value)


def test_the_thought_size_and_the_reserve_factor_are_read(tmp_path):
    """Par défaut, une pensée se génère par autant de tokens qu'un segment, et
    la réserve s'arrête à 8 fois ce nombre."""
    sheet = ModelSheet.load(DATA_DIR / "modeles" / "gemma-4-26b-a4b.toml")
    assert (sheet.thought_tokens, sheet.reserve_factor) == (None, 8)
    path = sheet_with(tmp_path, "tokens_par_segment = 16",
                      "tokens_par_segment = 16\ntokens_par_pensee = 6\nfacteur_reserve = 3")
    sheet = ModelSheet.load(path)
    assert (sheet.thought_tokens, sheet.reserve_factor) == (6, 3)


def test_a_missing_required_key_is_refused(tmp_path):
    path = sheet_with(tmp_path, 'consignes = "consignes/v2.md"\n', "")
    with pytest.raises(ValueError, match="obligatoire absente : \\[prompts\\] consignes"):
        ModelSheet.load(path)


def test_a_replaced_value_is_checked_too():
    sheet = ModelSheet.load(DATA_DIR / "modeles" / "gemma-4-26b-a4b.toml")
    with pytest.raises(ValueError, match="exposant"):
        dataclasses.replace(sheet, exponent=-1.0)


def test_an_empty_constraint_or_end_token_is_refused():
    sheet = ModelSheet.load(DATA_DIR / "modeles" / "gemma-4-26b-a4b.toml")
    with pytest.raises(ValueError, match="contrainte"):
        dataclasses.replace(sheet, constraint="")
    with pytest.raises(ValueError, match="fin de tour"):
        dataclasses.replace(sheet, end_token="")
    with pytest.raises(ValueError, match="suite d'ouverture"):
        dataclasses.replace(sheet, reply_suffix="")
