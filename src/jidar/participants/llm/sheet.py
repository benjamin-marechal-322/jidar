"""La fiche du modèle et les textes des prompts (conception 7.5) : des
données hors du code, un fichier TOML par modèle et des fichiers Markdown
pour les consignes et les profils.
"""

import math
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jidar.inference import Sampling

from .actions import LlmAction
from .prompt import FORMS, NEWLINE_MODES

#: Le dossier des données du dépôt (fiches, consignes, profils).
DATA_DIR = Path(__file__).resolve().parents[4] / "data"


#: Les clés de la fiche, par section, et le type de leur valeur (conception
#: 7.5) ; toute autre clé est refusée.
_SHEET_KEYS: dict[str, dict[str, type | tuple[type, ...]]] = {
    "modele": {"nom": str, "gabarit": dict, "fin_de_tour": str, "suite_ouverture": str},
    "prompts": {"consignes": str, "sections_joueur": list, "sections_mj": list,
                "forme_agir": str, "unites_prefill": int, "saut_de_ligne": str},
    "libelles": {action.value: str for action in LlmAction},
    "tirage": {"temperature": (int, float), "top_k": int, "top_p": (int, float),
               "contrainte": str},
    "decision": {"exposant": (int, float)},
    "generation": {"tokens_par_segment": int, "tokens_par_pensee": int,
                   "facteur_reserve": int},
}
_REQUIRED = {"modele": ("nom",), "prompts": ("consignes", "sections_joueur", "sections_mj")}


def _check_keys(raw: dict[str, Any]) -> None:
    """Refuse une section ou une clé inconnue, une clé obligatoire absente, une
    valeur du mauvais type."""
    for section, keys in raw.items():
        if section not in _SHEET_KEYS:
            raise ValueError(f"section inconnue : [{section}]")
        if not isinstance(keys, dict):
            raise ValueError(f"[{section}] doit être une section")
        for key, value in keys.items():
            expected = _SHEET_KEYS[section].get(key)
            if expected is None:
                raise ValueError(f"clé inconnue : [{section}] {key}")
            if isinstance(value, bool) or not isinstance(value, expected):
                raise ValueError(f"[{section}] {key} : valeur invalide {value!r}")
    for section, keys in _REQUIRED.items():
        for key in keys:
            if key not in raw.get(section, {}):
                raise ValueError(f"clé obligatoire absente : [{section}] {key}")


@dataclass(frozen=True)
class ModelSheet:
    """Les réglages propres à un modèle (conception 7.5). Une valeur hors de
    ses bornes est refusée à la construction, chargée ou remplacée
    (`dataclasses.replace`)."""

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
    labels: dict[str, str] = field(default_factory=dict)
    sampling: Sampling = Sampling()
    constraint: str | None = None
    exponent: float = 1.0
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

    def __post_init__(self) -> None:
        sampling = self.sampling
        finite = (self.exponent, sampling.temperature,
                  *(() if sampling.top_p is None else (sampling.top_p,)))
        problems = [
            (not all(math.isfinite(x) for x in finite), "valeur non finie (nan, inf)"),
            (self.constraint == "", "contrainte de caractères vide"),
            (self.end_token == "", "fin de tour vide"),
            (self.reply_suffix == "", "suite d'ouverture vide"),
            (not self.model, "modèle sans nom"),
            (not self.player_sections or not self.game_master_sections,
             "liste de sections de consignes vide"),
            (not all(self.labels.values()), "libellé d'action vide"),
            (self.agir_form not in FORMS, f"forme de question inconnue : {self.agir_form}"),
            (self.prefill_units < 1, f"unités de pré-remplissage < 1 : {self.prefill_units}"),
            (self.newline not in NEWLINE_MODES,
             f"saut de ligne inconnu : {self.newline!r}, attendu parmi {NEWLINE_MODES}"),
            # au moins 4 : un caractère tient en 4 tokens d'octets au plus, et une
            # génération doit pouvoir en écrire un entier (stream.extend)
            (self.segment_tokens < 4, f"tokens par segment < 4 : {self.segment_tokens}"),
            (self.thought_tokens is not None and self.thought_tokens < 4,
             f"tokens par pensée < 4 : {self.thought_tokens}"),
            (self.reserve_factor < 1, f"facteur de réserve < 1 : {self.reserve_factor}"),
            (not self.exponent > 0, f"exposant correctif ≤ 0 : {self.exponent}"),
            (sampling.temperature < 0, f"température < 0 : {sampling.temperature}"),
            (sampling.top_k is not None and sampling.top_k < 1, f"top-k < 1 : {sampling.top_k}"),
            (sampling.top_p is not None and not 0 < sampling.top_p <= 1,
             f"top-p hors de ]0, 1] : {sampling.top_p}"),
        ]
        unknown = set(self.labels) - {action.value for action in LlmAction}
        problems.append((bool(unknown), f"libellés d'actions inconnues : {sorted(unknown)}"))
        for wrong, message in problems:
            if wrong:
                raise ValueError(message)
        self._check_sections()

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
    def load(cls, path: Path | str, data_dir: Path = DATA_DIR) -> "ModelSheet":
        """Lit une fiche ; ses chemins sont relatifs à `data_dir`. Une section
        ou une clé inconnue, une clé obligatoire absente ou une valeur
        invalide lèvent `ValueError`, qui nomme la fiche."""
        with open(path, "rb") as file:
            raw = tomllib.load(file)
        try:
            _check_keys(raw)
            model, prompts, drawing = raw["modele"], raw["prompts"], raw.get("tirage", {})
            return cls(
                model=model["nom"],
                template_options=dict(model.get("gabarit", {})),
                consignes=data_dir / prompts["consignes"],
                player_sections=tuple(prompts["sections_joueur"]),
                game_master_sections=tuple(prompts["sections_mj"]),
                agir_form=prompts.get("forme_agir", "liste_etat"),
                prefill_units=prompts.get("unites_prefill", 12),
                newline=prompts.get("saut_de_ligne", "debut"),
                labels=dict(raw.get("libelles", {})),
                sampling=Sampling(
                    temperature=drawing.get("temperature", 1.0),
                    top_k=drawing.get("top_k"),
                    top_p=drawing.get("top_p"),
                ),
                constraint=drawing.get("contrainte"),
                exponent=raw.get("decision", {}).get("exposant", 1.0),
                segment_tokens=raw.get("generation", {}).get("tokens_par_segment", 16),
                thought_tokens=raw.get("generation", {}).get("tokens_par_pensee"),
                reserve_factor=raw.get("generation", {}).get("facteur_reserve", 8),
                end_token=model.get("fin_de_tour"),
                reply_suffix=model.get("suite_ouverture"),
            )
        except ValueError as error:
            raise ValueError(f"fiche {path} : {error}") from None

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
        content = re.sub(r"\n---\s*$", "", content.strip()).strip()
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
