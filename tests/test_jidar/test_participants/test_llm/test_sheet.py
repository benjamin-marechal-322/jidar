"""Fiche du modèle et textes des prompts (conception 7.5)."""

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
