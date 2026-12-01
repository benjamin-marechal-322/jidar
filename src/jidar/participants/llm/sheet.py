"""La fiche du modèle, les réglages de jeu et les textes des prompts
(conception 7.5) : des données hors du code — un fichier TOML par modèle, ce
qui lui est propre ; un fichier TOML de réglages de jeu, complet, ce qui
règle la table et s'optimise ; des fichiers Markdown pour les consignes et
les profils.
"""

import math
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jidar.inference import Sampling

from .actions import (
    EXPONENT_KEYS,
    LABEL_KEYS,
    LIST_LABELS,
    OTHER_LABELS,
    QUESTION_LABELS,
    complete_labels,
)
from .prompt import FORMS, NEWLINE_MODES

#: Le dossier des données du dépôt (fiches, consignes, profils).
DATA_DIR = Path(__file__).resolve().parents[4] / "data"


#: Les réglages de jeu par défaut (conception 7.5).
DEFAULT_SETTINGS = DATA_DIR / "reglages" / "defaut.toml"

Keys = dict[str, dict[str, type | tuple[type, ...]]]

#: La fiche du modèle : ce qui est propre au modèle servi (conception 7.5).
_SHEET_KEYS: Keys = {
    "modele": {"nom": str, "gabarit": dict, "fin_de_tour": str, "suite_ouverture": str,
               "saut_de_ligne": str},
    "generation": {"contrainte": str, "facteur_reserve": int},
}
_SHEET_REQUIRED = {"modele": ("nom",)}

#: Les réglages de jeu : ce qui règle la table et s'optimise (conception 7.5) ;
#: toutes les clés sont obligatoires — un fichier de réglages est complet.
_SETTINGS_KEYS: Keys = {
    "textes": {"consignes": str, "sections_joueur": list, "sections_mj": list, "profils": str},
    "question": {"forme": str, "unites_prefill": int},
    "libelles": {key: str for key in LABEL_KEYS},
    "exposants": {key: (int, float) for key in EXPONENT_KEYS},
    "tirage": {"temperature": (int, float), "top_k": int, "top_p": (int, float)},
    "generation": {"tokens_par_segment": int, "tokens_par_pensee": int},
}
_SETTINGS_REQUIRED = {section: tuple(keys) for section, keys in _SETTINGS_KEYS.items()}


def _check_keys(raw: dict[str, Any], known: Keys, required: dict[str, tuple[str, ...]]) -> None:
    """Refuse une section ou une clé inconnue, une clé obligatoire absente, une
    valeur du mauvais type."""
    for section, keys in raw.items():
        if section not in known:
            raise ValueError(f"section inconnue : [{section}]")
        if not isinstance(keys, dict):
            raise ValueError(f"[{section}] doit être une section")
        for key, value in keys.items():
            expected = known[section].get(key)
            if expected is None:
                raise ValueError(f"clé inconnue : [{section}] {key}")
            if isinstance(value, bool) or not isinstance(value, expected):
                raise ValueError(f"[{section}] {key} : valeur invalide {value!r}")
    for section, keys in required.items():
        for key in keys:
            if key not in raw.get(section, {}):
                raise ValueError(f"clé obligatoire absente : [{section}] {key}")


def _check_model(raw: dict[str, Any]) -> None:
    """Les valeurs de la fiche du modèle, avant les réglages de jeu : une
    erreur nomme ainsi le bon fichier."""
    model, generation = raw["modele"], raw.get("generation", {})
    problems = [
        (not model["nom"], "modèle sans nom"),
        (model.get("fin_de_tour") == "", "fin de tour vide"),
        (model.get("suite_ouverture") == "", "suite d'ouverture vide"),
        (model.get("saut_de_ligne", "debut") not in NEWLINE_MODES,
         f"saut de ligne inconnu : {model.get('saut_de_ligne')!r}"),
        (generation.get("contrainte") == "", "contrainte de caractères vide"),
        (generation.get("facteur_reserve", 8) < 1,
         f"facteur de réserve < 1 : {generation.get('facteur_reserve')}"),
    ]
    for wrong, message in problems:
        if wrong:
            raise ValueError(message)


def _read_toml(path: Path | str) -> dict[str, Any]:
    with open(path, "rb") as file:
        return tomllib.load(file)


@dataclass(frozen=True)
class ModelSheet:
    """Les réglages d'un participant LLM (conception 7.5) : ceux du modèle (sa
    fiche) et ceux du jeu (les réglages de jeu). Une valeur hors de ses
    bornes est refusée à la construction, chargée ou remplacée
    (`dataclasses.replace`). Construits dans le code (tests), les libellés
    absents sont ceux de la forme de la question, les exposants absents
    valent 1 ; un fichier de réglages, lui, donne tout."""

    model: str
    template_options: dict[str, Any]
    consignes: Path
    player_sections: tuple[str, ...]
    game_master_sections: tuple[str, ...]
    agir_form: str = "liste_etat"
    prefill_units: int = 12
    #: Où vont les sauts de ligne en tokenisant mot par mot : au début du mot
    #: qui suit (`debut`) ou à la fin du mot qui précède (`fin`) ; la règle de
    #: tokenisation (conception 7.3) choisit selon le tokeniseur du modèle.
    newline: str = "debut"
    #: Les libellés des actions, par situation (`LABEL_KEYS`).
    labels: dict[str, str] | None = None
    sampling: Sampling = Sampling()
    constraint: str | None = None
    #: Les exposants correctifs k (spec III.2), par situation (`EXPONENT_KEYS`).
    exponents: dict[str, float] | None = None
    segment_tokens: int = 16
    #: Tokens demandés par génération de pensée ; ceux d'un segment par défaut.
    thought_tokens: int | None = None
    #: Au-delà de ce multiple des tokens d'une génération, en réserve sans fin
    #: de mot, la locution ou la pensée s'arrête (conception 7.4).
    reserve_factor: int = 8
    #: Le token de fin de tour, s'il ne se déduit pas du gabarit (le texte du
    #: token ; conception 7.2).
    end_token: str | None = None
    #: La suite qui prolonge le prompt de génération du gabarit jusqu'au début
    #: de la réponse (Muse Glimmer : ` to=user<|message|>`) ; aucune par défaut
    #: (conception 7.3).
    reply_suffix: str | None = None
    #: Le fichier des profils des participants.
    profiles: Path | None = None

    def __post_init__(self) -> None:
        if self.labels is None:
            defaults = QUESTION_LABELS if self.agir_form == "question" else LIST_LABELS
            object.__setattr__(self, "labels", dict(defaults))
        if self.exponents is None:
            object.__setattr__(self, "exponents", dict.fromkeys(EXPONENT_KEYS, 1.0))
        sampling = self.sampling
        exponents = list(self.exponents.values())
        finite = (*exponents, sampling.temperature,
                  *(() if sampling.top_p is None else (sampling.top_p,)))
        problems = [
            (not all(math.isfinite(x) for x in finite), "valeur non finie (nan, inf)"),
            (self.constraint == "", "contrainte de caractères vide"),
            (self.end_token == "", "fin de tour vide"),
            (self.reply_suffix == "", "suite d'ouverture vide"),
            (not self.model, "modèle sans nom"),
            (not self.player_sections or not self.game_master_sections,
             "liste de sections de consignes vide"),
            (set(self.labels) != set(LABEL_KEYS),
             f"libellés : il faut exactement {list(LABEL_KEYS)}"),
            (not all(isinstance(text, str) and text.strip() for text in self.labels.values()),
             "libellé d'action vide"),
            (any("{autre}" in text for key, text in self.labels.items()
                 if key not in OTHER_LABELS and isinstance(text, str)),
             f"{{autre}} hors des libellés où quelqu'un d'autre parle ({list(OTHER_LABELS)})"),
            (set(self.exponents) != set(EXPONENT_KEYS),
             f"exposants : il faut exactement {list(EXPONENT_KEYS)}"),
            (not all(0 < k <= 1 for k in exponents if math.isfinite(k)),
             f"exposant hors de ]0, 1] : {self.exponents}"),
            (self.agir_form not in FORMS, f"forme de question inconnue : {self.agir_form}"),
            (self.prefill_units < 1, f"unités de pré-remplissage < 1 : {self.prefill_units}"),
            (self.newline not in NEWLINE_MODES,
             f"saut de ligne inconnu : {self.newline!r}, attendu parmi {NEWLINE_MODES}"),
            (self.segment_tokens < 1, f"tokens par segment < 1 : {self.segment_tokens}"),
            (self.thought_tokens is not None and self.thought_tokens < 1,
             f"tokens par pensée < 1 : {self.thought_tokens}"),
            (self.reserve_factor < 1, f"facteur de réserve < 1 : {self.reserve_factor}"),
            (sampling.temperature < 0, f"température < 0 : {sampling.temperature}"),
            (sampling.top_k is not None and sampling.top_k < 1, f"top-k < 1 : {sampling.top_k}"),
            (sampling.top_p is not None and not 0 < sampling.top_p <= 1,
             f"top-p hors de ]0, 1] : {sampling.top_p}"),
        ]
        for wrong, message in problems:
            if wrong:
                raise ValueError(message)
        self._check_sections()
        if self.profiles is not None and not self.profiles.is_file():
            raise ValueError(f"profils illisibles : {self.profiles}")

    def _check_sections(self) -> None:
        """Les sections nommées existent dans le fichier de consignes."""
        names = (*self.player_sections, *self.game_master_sections)
        if not all(isinstance(name, str) for name in names):
            raise ValueError(f"sections : des noms attendus : {list(names)}")
        try:
            found = sections(self.consignes)
        except (OSError, IndexError) as error:
            raise ValueError(f"consignes illisibles ({self.consignes}) : {error}") from None
        missing = [name for name in names if name not in found]
        if missing:
            raise ValueError(f"sections absentes de {self.consignes.name} : {missing}")

    @classmethod
    def load(cls, path: Path | str, settings: Path | str = DEFAULT_SETTINGS) -> "ModelSheet":
        """Lit la fiche du modèle et les réglages de jeu ; les chemins des
        réglages sont relatifs à leur fichier. Une section ou une clé
        inconnue, une clé obligatoire absente — dans les réglages, toutes le
        sont — ou une valeur invalide lèvent `ValueError`, qui nomme le
        fichier fautif."""
        raw = _read_toml(path)
        try:
            _check_keys(raw, _SHEET_KEYS, _SHEET_REQUIRED)
            _check_model(raw)
        except ValueError as error:
            raise ValueError(f"fiche {path} : {error}") from None
        game = _read_toml(settings)
        if isinstance(game.get("libelles"), dict):  # des réglages d'avant : complétés
            game["libelles"] = complete_labels(game["libelles"])
        try:
            _check_keys(game, _SETTINGS_KEYS, _SETTINGS_REQUIRED)
            model, generation = raw["modele"], raw.get("generation", {})
            texts, question, drawing = game["textes"], game["question"], game["tirage"]
            base = Path(settings).resolve().parent
            top_k, top_p = drawing["top_k"], drawing["top_p"]
            if top_k < 0 or not 0 < top_p <= 1:
                raise ValueError(f"top-k < 0 ou top-p hors de ]0, 1] : {top_k}, {top_p}")
            return cls(
                model=model["nom"],
                template_options=dict(model.get("gabarit", {})),
                newline=model.get("saut_de_ligne", "debut"),
                end_token=model.get("fin_de_tour"),
                reply_suffix=model.get("suite_ouverture"),
                constraint=generation.get("contrainte"),
                reserve_factor=generation.get("facteur_reserve", 8),
                consignes=(base / texts["consignes"]).resolve(),
                player_sections=tuple(texts["sections_joueur"]),
                game_master_sections=tuple(texts["sections_mj"]),
                profiles=(base / texts["profils"]).resolve(),
                agir_form=question["forme"],
                prefill_units=question["unites_prefill"],
                labels=dict(game["libelles"]),
                exponents={key: float(k) for key, k in game["exposants"].items()},
                sampling=Sampling(
                    temperature=drawing["temperature"],
                    top_k=top_k if top_k > 0 else None,
                    top_p=top_p if top_p < 1 else None,
                ),
                segment_tokens=game["generation"]["tokens_par_segment"],
                thought_tokens=game["generation"]["tokens_par_pensee"],
            )
        except ValueError as error:
            raise ValueError(f"réglages {settings} : {error}") from None

    def game_settings(self) -> dict[str, Any]:
        """Les réglages de jeu, sections et clés d'un fichier de réglages
        (`load`), chemins absolus : ce qu'un enregistrement garde de la
        partie, ce qu'un candidat de l'optimisation écrit."""
        sampling = self.sampling
        return {
            "textes": {"consignes": str(self.consignes),
                       "sections_joueur": list(self.player_sections),
                       "sections_mj": list(self.game_master_sections),
                       "profils": str(self.profiles) if self.profiles else ""},
            "question": {"forme": self.agir_form, "unites_prefill": self.prefill_units},
            "libelles": dict(self.labels),
            "exposants": dict(self.exponents),
            "tirage": {"temperature": sampling.temperature, "top_k": sampling.top_k or 0,
                       "top_p": 1.0 if sampling.top_p is None else sampling.top_p},
            "generation": {"tokens_par_segment": self.segment_tokens,
                           "tokens_par_pensee": self.thought_tokens or self.segment_tokens},
        }

    def system_text(self, game_master: bool) -> str:
        """Le message système : les sections des consignes propres au rôle."""
        parts = sections(self.consignes)
        names = self.game_master_sections if game_master else self.player_sections
        return "\n\n".join(parts[name] for name in names)


def unwrap(text: str) -> str:
    """Recolle les lignes coupées à la main : une ligne qui ne commence ni un
    élément de liste ni un titre prolonge la précédente. Un bloc entre
    clôtures « ``` » (un extrait de transcript) est gardé tel quel."""
    out: list[str] = []
    fenced = False
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped.startswith("```"):
            fenced = not fenced
            out.append(line.rstrip())
            continue
        if fenced:
            out.append(line.rstrip())
            continue
        starts_block = not stripped or stripped.startswith(("- ", "#"))
        if out and out[-1].strip() and not starts_block:
            out[-1] = out[-1].rstrip() + " " + stripped
        else:
            out.append(line.rstrip())
    return "\n".join(out)


def sections(path: Path) -> dict[str, str]:
    """Les sections `## Titre` d'un fichier de textes, après sa première ligne
    `---` (ce qui précède la décrit), lignes recollées."""
    text = path.read_text(encoding="utf-8")
    body = text.split("\n---\n", 1)[1]
    found: dict[str, str] = {}
    for chunk in re.split(r"^## ", body, flags=re.M)[1:]:
        title, _, content = chunk.partition("\n")
        content = re.sub(r"(\n---\s*)+$", "", content.strip()).strip()
        found[title.strip()] = unwrap(content)
    return found


def profile_text(name: str, path: Path = DATA_DIR / "profils.md") -> str:
    """Le profil d'un participant : sa section du fichier des profils."""
    return sections(path)[name]


#: Le titre des notes du MJ dans son profil (provisoire, en attendant les
#: documents, spec I.9).
NOTES_TITLE = "Tes notes de MJ, que toi seul connais :"


def scenario_text(path: Path) -> str:
    """Le scénario d'un fichier : ce qui suit sa première ligne `---`, lignes
    recollées."""
    text = path.read_text(encoding="utf-8")
    return unwrap(text.split("\n---\n", 1)[1].strip())


def game_master_profile(name: str, scenario: Path, path: Path = DATA_DIR / "profils.md") -> str:
    """Le profil d'un MJ suivi de ses notes, le scénario. Provisoire : à terme,
    le scénario sera un document remis au MJ (spec I.9)."""
    return f"{profile_text(name, path)}\n\n{NOTES_TITLE}\n\n{scenario_text(scenario)}"
