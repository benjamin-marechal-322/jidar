"""Un candidat de l'optimisation (conception 9) : des consignes, des profils
et des réglages de jeu complets, avec son intention — ce qu'il essaie, et
pourquoi. Il s'écrit dans un dossier — `consignes.md`, `profils.md`,
`reglages.toml`, `candidat.json` — et se charge comme n'importe quels
réglages."""

import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jidar.participants.llm import ModelSheet
from jidar.participants.llm.actions import complete_labels
from jidar.participants.llm.sheet import sections
from jidar.table import LLM_TABLE

#: Les sections des consignes d'un candidat, et celles de chaque rôle.
CONSIGNES_SECTIONS = ("Tronc commun", "Section joueur", "Section MJ")
PLAYER_SECTIONS = ["Tronc commun", "Section joueur"]
GAME_MASTER_SECTIONS = ["Tronc commun", "Section MJ"]
#: Les profils d'un candidat : un par participant de la table, MJ en tête.
PROFILE_NAMES = tuple(p.name for p in LLM_TABLE)


def _completed(settings: dict[str, Any]) -> dict[str, Any]:
    """Des réglages d'avant les gestes de la main quand on a la parole, leurs
    libellés complétés (`complete_labels`)."""
    if isinstance(settings.get("libelles"), dict):
        settings["libelles"] = complete_labels(settings["libelles"])
    return settings


@dataclass
class Candidate:
    """Un candidat : son nom, sa génération, ses parents (les candidats
    montrés au générateur qui l'a proposé), son intention, le texte de chaque
    section de ses consignes et de chaque profil, et ses réglages de jeu hors
    `[textes]` (`question`, `libelles`, `exposants`, `tirage`, `generation`)."""

    name: str
    intention: str
    consignes: dict[str, str]
    profils: dict[str, str]
    settings: dict[str, dict[str, Any]]
    parents: list[str] = field(default_factory=list)
    generation: int = 0

    def write(self, folder: Path) -> Path:
        """Écrit le candidat dans son dossier ; rend le chemin de ses réglages."""
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "consignes.md").write_text(
            texts_file(f"Consignes du candidat {self.name}", self.consignes), encoding="utf-8")
        (folder / "profils.md").write_text(
            texts_file(f"Profils du candidat {self.name}", self.profils), encoding="utf-8")
        settings = {"textes": {"consignes": "consignes.md", "sections_joueur": PLAYER_SECTIONS,
                               "sections_mj": GAME_MASTER_SECTIONS, "profils": "profils.md"},
                    **self.settings}
        path = folder / "reglages.toml"
        path.write_text(dump_toml(settings), encoding="utf-8")
        info = {"nom": self.name, "intention": self.intention, "parents": self.parents,
                "generation": self.generation}
        (folder / "candidat.json").write_text(json.dumps(info, ensure_ascii=False, indent=1),
                                              encoding="utf-8")
        return path

    @classmethod
    def read(cls, folder: Path) -> "Candidate":
        """Le candidat écrit dans `folder` (textes tels que chargés : lignes
        recollées)."""
        info = json.loads((folder / "candidat.json").read_text(encoding="utf-8"))
        settings = _completed(tomllib.loads((folder / "reglages.toml").read_text(
            encoding="utf-8")))
        settings.pop("textes", None)
        return cls(info["nom"], info["intention"], sections(folder / "consignes.md"),
                   sections(folder / "profils.md"), settings, info.get("parents", []),
                   info.get("generation", 0))

    @classmethod
    def from_settings(cls, name: str, intention: str, path: Path) -> "Candidate":
        """Un candidat de départ tiré d'un fichier de réglages de jeu existant,
        dont les sections de consignes sont celles d'un candidat."""
        raw = _completed(tomllib.loads(path.read_text(encoding="utf-8")))
        texts = raw.pop("textes")
        if (texts["sections_joueur"], texts["sections_mj"]) != (PLAYER_SECTIONS,
                                                                GAME_MASTER_SECTIONS):
            raise ValueError(f"{path.name} : sections de consignes inattendues")
        found = sections(path.parent / texts["consignes"])
        profiles = sections(path.parent / texts["profils"])
        return cls(name, intention, {key: found[key] for key in CONSIGNES_SECTIONS},
                   {key: profiles[key] for key in PROFILE_NAMES}, raw)


def _clean(text: str) -> str:
    """Le texte d'une section, tel qu'il ne déborde pas sur la suivante : ses
    titres `## ` descendent d'un niveau, ses lignes `---` disparaissent."""
    lines = [("#" + line if re.match(r"## ", line) else line)
             for line in text.strip().split("\n") if line.strip() != "---"]
    return "\n".join(lines).strip()


def texts_file(title: str, parts: dict[str, str]) -> str:
    """Un fichier de textes (consignes, profils) : un titre, la ligne `---`,
    puis une section `## …` par texte (conception 7.5)."""
    body = "\n\n---\n\n".join(f"## {key}\n\n{_clean(text)}" for key, text in parts.items())
    return f"# {title}\n\nÉcrit par l'optimisation (conception 9).\n\n---\n\n{body}\n"


def check(folder: Path, fiche: Path) -> ModelSheet:
    """Charge le candidat écrit dans `folder` avec la fiche du modèle, et
    vérifie que ses profils ont une section pour chaque participant de la
    table ; `ValueError` sinon."""
    sheet = ModelSheet.load(fiche, folder / "reglages.toml")
    try:
        found = sections(sheet.profiles)
    except IndexError:
        raise ValueError("profils sans ligne « --- » avant leurs sections") from None
    missing = [name for name in PROFILE_NAMES if not found.get(name)]
    if missing:
        raise ValueError(f"profils absents ou vides : {missing}")
    texts = sections(sheet.consignes)
    empty = [name for name in CONSIGNES_SECTIONS if not texts.get(name)]
    if empty:
        raise ValueError(f"sections de consignes vides : {empty}")
    return sheet


def _toml_value(value: Any) -> str:
    match value:
        case bool():
            return "true" if value else "false"
        case int() | float():
            return repr(value)
        case str():
            escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
            return f'"{escaped}"'
        case list():
            return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    raise ValueError(f"valeur non écrivable en TOML : {value!r}")


def dump_toml(data: dict[str, dict[str, Any]]) -> str:
    """Des sections de clés simples (textes, nombres, listes de textes) en
    TOML."""
    lines = []
    for section, keys in data.items():
        if not isinstance(keys, dict):
            raise ValueError(f"[{section}] : une table de clés attendue")
        lines.append(f"[{section}]")
        lines += [f"{key} = {_toml_value(value)}" for key, value in keys.items()]
        lines.append("")
    return "\n".join(lines)
